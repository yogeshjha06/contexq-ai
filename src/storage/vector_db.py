"""
Vector Database Manager
Stores entity embeddings and metadata in Milvus for semantic search
"""

from pymilvus import (
    connections,
    utility,
    FieldSchema,
    CollectionSchema,
    DataType,
    Collection,
)
import logging
from typing import List, Dict, Optional
import hashlib
from datetime import datetime

from ..config.settings import settings, get_milvus_config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class VectorDBManager:
    """Manage entity embeddings and metadata in Milvus"""
    
    def __init__(self):
        self.config = get_milvus_config()
        self.collection_name = settings.milvus_collection
        self.collection = None
        
    def connect(self):
        """Connect to Milvus"""
        logger.info(f"Connecting to Milvus at {self.config['host']}:{self.config['port']}")
        
        connections.connect(
            alias="default",
            host=self.config['host'],
            port=self.config['port']
        )
        
        logger.info(f"Connected to Milvus version: {utility.get_server_version()}")
    
    def create_collection(self, drop_existing: bool = False):
        """Create Milvus collection for corporate entities"""
        
        if drop_existing and utility.has_collection(self.collection_name):
            logger.info(f"Dropping existing collection: {self.collection_name}")
            utility.drop_collection(self.collection_name)
        
        if utility.has_collection(self.collection_name):
            logger.info(f"Collection '{self.collection_name}' already exists, loading...")
            self.collection = Collection(self.collection_name)
            return self.collection
        
        logger.info(f"Creating collection: {self.collection_name}")
        
        # Define schema
        fields = [
            FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
            FieldSchema(name="entity_id", dtype=DataType.VARCHAR, max_length=100),
            FieldSchema(name="corporate_name", dtype=DataType.VARCHAR, max_length=500),
            FieldSchema(name="industry_sector", dtype=DataType.VARCHAR, max_length=200),
            FieldSchema(name="activity_regions", dtype=DataType.VARCHAR, max_length=500),
            FieldSchema(name="metadata_json", dtype=DataType.VARCHAR, max_length=5000),
            # Embedding vector (using simple 48-dim hash for now)
            FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=48),
        ]
        
        schema = CollectionSchema(
            fields=fields,
            description="Corporate entity knowledge graph and metadata"
        )
        
        self.collection = Collection(
            name=self.collection_name,
            schema=schema
        )
        
        logger.info(f"Collection '{self.collection_name}' created successfully")
        return self.collection
    
    def create_index(self):
        """Create vector index for fast similarity search"""
        logger.info("Creating vector index...")
        
        index_params = {
            "metric_type": "L2",
            "index_type": "IVF_FLAT",
            "params": {"nlist": 128}
        }
        
        self.collection.create_index(
            field_name="embedding",
            index_params=index_params
        )
        
        logger.info("Index created successfully")
    
    def generate_embedding(self, entity: Dict) -> List[float]:
        """
        Generate embedding for entity
        """
        # Combine key fields
        text = f"{entity.get('corporate_name_canonical', '')} {entity.get('industry_sector', '')} {entity.get('activity_regions', '')}"
        
        # Simple hash-based embedding (replace with real embedding model)
        hash_val = hashlib.sha384(text.encode()).digest()
        # Convert 48 bytes to 48 floats
        embedding = [float(b) / 255.0 for b in hash_val]
        
        # Normalize to unit vector
        norm = sum(x**2 for x in embedding) ** 0.5
        embedding = [x / norm for x in embedding]
        
        return embedding
    
    def insert_entities(self, entities: List[Dict]):
        """
        Insert entities into Milvus
        """
        if not entities:
            logger.info("No entities to insert into Milvus.")
            return

        if not self.collection:
            self.create_collection()

        logger.info(f"Inserting {len(entities)} entities into Milvus...")
        
        # Prepare data
        entity_ids = []
        corporate_names = []
        industry_sectors = []
        activity_regions = []
        metadata_jsons = []
        embeddings = []
        
        for entity in entities:
            entity_ids.append(entity.get('entity_id', ''))
            
            # Support both naming conventions
            name = entity.get('corporate_name_canonical') or entity.get('company_name') or ""
            corporate_names.append(name)
            
            industry_sectors.append(entity.get('industry_sector') or "")
            activity_regions.append(entity.get('activity_regions') or "")
            
            # Store full metadata as JSON string - capture EVERYTHING
            import json
            # Create a copy and ensure it has necessary flags for isolation
            metadata = entity.copy()
            # Ensure last_updated is present
            if 'last_updated' not in metadata:
                metadata['last_updated'] = entity.get('enrichment_timestamp') or datetime.now().isoformat()
            
            metadata_jsons.append(json.dumps(metadata, default=str))
            
            # Generate embedding
            embedding = self.generate_embedding(entity)
            embeddings.append(embedding)
        
        # Insert data
        data = [
            entity_ids,
            corporate_names,
            industry_sectors,
            activity_regions,
            metadata_jsons,
            embeddings,
        ]
        
        self.collection.insert(data)
        self.collection.flush()
        
        logger.info(f"Inserted {len(entities)} entities. Total: {self.collection.num_entities}")
    
    def search_similar(
        self, 
        query_text: str, 
        top_k: int = 5
    ) -> List[Dict]:
        """
        Search for similar entities
        """
        logger.info(f"Searching for: {query_text}")
        
        # Load collection to memory
        self.collection.load()
        
        # Generate query embedding
        query_entity = {"corporate_name_canonical": query_text}
        query_vector = [self.generate_embedding(query_entity)]
        
        search_params = {
            "metric_type": "L2",
            "params": {"nprobe": 10}
        }
        
        results = self.collection.search(
            data=query_vector,
            anns_field="embedding",
            param=search_params,
            limit=top_k,
            output_fields=["entity_id", "corporate_name", "industry_sector", "metadata_json"]
        )
        
        # Format results
        formatted_results = []
        for hits in results:
            for hit in hits:
                formatted_results.append({
                    "entity_id": hit.entity.get('entity_id'),
                    "corporate_name": hit.entity.get('corporate_name'),
                    "industry_sector": hit.entity.get('industry_sector'),
                    "metadata": hit.entity.get('metadata_json'),
                    "distance": hit.distance,
                })
        
        logger.info(f"Found {len(formatted_results)} similar entities")
        return formatted_results

    def delete_entity(self, entity_id: str):
        """Delete an entity by ID from Milvus"""
        if not self.collection:
            self.create_collection()
        self.collection.load()
        expr = f"entity_id == '{entity_id}'"
        res = self.collection.delete(expr)
        self.collection.flush()
        logger.info(f"Deleted entity {entity_id}: {res}")
        return res

    def get_all_entity_ids(self) -> List[str]:
        """Fetch all entity IDs currently in the vector store"""
        try:
            if not self.collection:
                self.create_collection()
            self.collection.load()
            res = self.collection.query(expr="id >= 0", output_fields=["entity_id"])
            return [r['entity_id'] for r in res]
        except Exception as e:
            logger.error(f"Error fetching entity IDs: {e}")
            return []

    def prune(self):
        """Drop and recreate everything to start clean"""
        if not self.collection:
            self.connect()
        
        logger.info(f"Pruning Milvus collection: {self.collection_name}")
        self.create_collection(drop_existing=True)
        self.create_index()
        logger.info("Vector prune complete.")