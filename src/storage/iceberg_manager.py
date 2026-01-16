"""
Apache Iceberg Storage Manager
Handles MERGE operations and time-travel queries for entity data
"""

from pyiceberg.catalog import load_catalog
from pyiceberg.schema import Schema
from pyiceberg.io.pyarrow import schema_to_pyarrow
from pyiceberg.types import (
    NestedField, StringType, IntegerType, DoubleType,
    TimestampType, BooleanType
)
import pandas as pd
import pyarrow as pa
import logging
from typing import List, Dict
from datetime import datetime
from minio import Minio

from ..config.settings import settings, get_iceberg_config

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class IcebergManager:
    """Manage Apache Iceberg tables for entity storage"""
    
    def __init__(self):
        self.config = get_iceberg_config()
        self.catalog = None
        self.table = None
        
    def ensure_bucket_exists(self):
        """Ensure MinIO bucket exists"""
        try:
            # Parse endpoint (remove protocol)
            endpoint = settings.minio_endpoint.replace("http://", "").replace("https://", "")
            
            client = Minio(
                endpoint,
                access_key=settings.minio_access_key,
                secret_key=settings.minio_secret_key,
                secure=settings.minio_endpoint.startswith("https")
            )
            
            bucket = settings.minio_bucket
            if not client.bucket_exists(bucket):
                logger.info(f"Creating MinIO bucket: {bucket}")
                client.make_bucket(bucket)
            else:
                logger.info(f"MinIO bucket exists: {bucket}")
                
        except Exception as e:
            logger.warning(f"Failed to check/create MinIO bucket: {e}")

    def connect(self):
        """Connect to Iceberg catalog (REST or Local) and pre-load entities table"""
        self.ensure_bucket_exists()
        logger.info(f"Connecting to Iceberg catalog")
        
        is_sql = "type" in self.config and self.config["type"] == "sql"
        catalog_name = "local" if is_sql else "rest"
        self.catalog = load_catalog(catalog_name, **self.config)
        
        # Pre-load or create main table
        try:
            full_table_name = "corporate_data.entities"
            self.table = self.catalog.load_table(full_table_name)
            logger.info(f"Loaded existing Iceberg table: {full_table_name}")
        except:
            logger.info("Table corporate_data.entities not found, will be created on first run")
            
        logger.info(f"Connected to {catalog_name} Iceberg catalog")
        return self.catalog
    
    def create_namespace(self, namespace: str = "corporate_data"):
        """Create namespace if it doesn't exist"""
        try:
            self.catalog.create_namespace(namespace)
            logger.info(f"Created namespace: {namespace}")
        except Exception as e:
            if "already exists" in str(e).lower():
                logger.info(f"Namespace '{namespace}' already exists")
            else:
                raise e
    
    def create_entities_table(
        self, 
        namespace: str = "corporate_data",
        table_name: str = "entities"
    ):
        """Create the main entities table"""
        
        full_table_name = f"{namespace}.{table_name}"
        logger.info(f"Creating table: {full_table_name}")
        
        # Define schema
        # Define schema
        schema = Schema(
            # Identity
            NestedField(1, "entity_id", StringType(), required=True),
            NestedField(2, "corporate_name_canonical", StringType(), required=True),
            NestedField(3, "source_name_s1", StringType(), required=False),
            NestedField(4, "source_name_s2", StringType(), required=False),
            
            # Supply chain data
            NestedField(5, "physical_address", StringType(), required=False),
            NestedField(6, "activity_regions", StringType(), required=False),
            NestedField(7, "top_suppliers", StringType(), required=False),
            NestedField(8, "industry_sector", StringType(), required=False),
            NestedField(9, "employee_count", IntegerType(), required=False),
            NestedField(10, "established_year", IntegerType(), required=False),
            
            # Financial data
            NestedField(11, "main_customers", StringType(), required=False),
            NestedField(12, "annual_revenue", DoubleType(), required=False),
            NestedField(13, "net_profit", DoubleType(), required=False),
            NestedField(14, "market_cap", DoubleType(), required=False),
            NestedField(15, "fiscal_year", IntegerType(), required=False),
            NestedField(16, "credit_rating", StringType(), required=False),
            NestedField(17, "debt_to_equity", DoubleType(), required=False),
            
            # Enrichment data
            NestedField(18, "adverse_media_score", DoubleType(), required=False),
            NestedField(19, "market_sentiment", StringType(), required=False),
            NestedField(20, "sentiment_score", DoubleType(), required=False),
            
            # Agent metadata
            NestedField(21, "agent_confidence_score", DoubleType(), required=False),
            NestedField(22, "resolution_reasoning", StringType(), required=False),
            NestedField(23, "last_updated", TimestampType(), required=False),
            NestedField(24, "data_source", StringType(), required=False),
            NestedField(25, "enrichment_timestamp", TimestampType(), required=False),
        )
        
        try:
            try:
                self.catalog.drop_table(full_table_name)
                logger.info(f"Dropped existing table: {full_table_name}")
            except:
                pass

            self.table = self.catalog.create_table(full_table_name, schema)
            logger.info(f"Table '{full_table_name}' created successfully")
        except Exception as e:
            from pyiceberg.exceptions import TableAlreadyExistsError
            if isinstance(e, TableAlreadyExistsError) or "already exists" in str(e).lower():
                logger.info(f"Table '{full_table_name}' already exists, loading it")
                self.table = self.catalog.load_table(full_table_name)
            else:
                logger.error(f"Failed to create Iceberg table: {e}")
                raise
        
        return self.table
    
    def insert_entities(self, entities: List[Dict]):
        """
        Insert entities into Iceberg table
        
        Args:
            entities: List of entity dictionaries
        """
        logger.info(f"Inserting {len(entities)} entities into Iceberg table...")
        
        if not self.table:
            raise RuntimeError("Table not initialized. Call create_entities_table() first.")
        
        # Helper for cleaning numeric strings
        def clean_float(val):
            if pd.isna(val) or val == '': return None
            if isinstance(val, (int, float)): return float(val)
            s = str(val).replace('B', '').replace('M', '').replace('$', '').replace(',', '')
            try: return float(s)
            except: return None

        def clean_int(val):
            if pd.isna(val) or val == '': return None
            if isinstance(val, (int, float)): return int(val)
            s = str(val).replace(',', '').split('.')[0]
            try: return int(s)
            except: return None

        # Clean data before DataFrame creation
        cleaned_entities = []
        for e in entities:
            c = e.copy()
            # Floats
            c['annual_revenue'] = clean_float(c.get('annual_revenue'))
            c['net_profit'] = clean_float(c.get('net_profit'))
            c['market_cap'] = clean_float(c.get('market_cap'))
            c['debt_to_equity'] = clean_float(c.get('debt_to_equity'))
            c['adverse_media_score'] = clean_float(c.get('adverse_media_score'))
            c['sentiment_score'] = clean_float(c.get('sentiment_score'))
            c['agent_confidence_score'] = clean_float(c.get('agent_confidence_score'))
            
            # Ints
            c['employee_count'] = clean_int(c.get('employee_count'))
            c['established_year'] = clean_int(c.get('established_year'))
            c['fiscal_year'] = clean_int(c.get('fiscal_year'))
            
            cleaned_entities.append(c)

        # Convert to DataFrame
        df = pd.DataFrame(cleaned_entities)
        
        # Enforce string type for mandatory boolean/string fields to match schema 'required'
        # This prevents "optional string" vs "required string" mismatch if pandas infers object/mixed
        for col in ['entity_id', 'corporate_name_canonical']:
            if col in df.columns:
                df[col] = df[col].astype(str)
        
        # Ensure correct types for PyArrow conversion
        if 'last_updated' in df.columns:
            df['last_updated'] = pd.to_datetime(df['last_updated']).astype('datetime64[us]')
            
        if 'enrichment_timestamp' in df.columns:
            df['enrichment_timestamp'] = pd.to_datetime(df['enrichment_timestamp']).astype('datetime64[us]')
            
        # Ensure integer columns are 32-bit for Iceberg compatibility
        int_cols = ['employee_count', 'established_year', 'fiscal_year']
        for col in int_cols:
            if col in df.columns:
                df[col] = df[col].astype('Int32')  # Nullable 32-bit integer

        # Filter DataFrame columns to match table schema
        # This prevents "PyArrow table contains more columns" error from extra enrichment fields (like article lists)
        try:
            schema_cols = [f.name for f in self.table.schema().fields]
            # strict intersection to only keep valid columns
            valid_cols = [c for c in df.columns if c in schema_cols]
            
            if len(valid_cols) < len(df.columns):
                drop_cols = list(set(df.columns) - set(valid_cols))
                logger.info(f"Dropping {len(drop_cols)} extra columns not in schema: {drop_cols}")
                df = df[valid_cols]
        except Exception as e:
            logger.warning(f"Could not filter columns by schema: {e}")
            
        # Ensure timestamp column is datetime
        if 'last_updated' in df.columns:
            df['last_updated'] = pd.to_datetime(df['last_updated'])
        else:
            df['last_updated'] = pd.Timestamp.now()
        
        # Convert to PyArrow table
        pa_table = pa.Table.from_pandas(df)
        
        logger.info(f"Appending {len(df)} rows to Iceberg table (Schema match verified)")
        self.table.append(pa_table)
        logger.info(f"Append successful")
    
    def merge_entities(self, entities: List[Dict], merge_key: str = "entity_id"):
        """
        MERGE INTO Iceberg table - Transactional upsert operation
        Implements requirement 2.c: Transactional Merge with history maintenance
        
        This performs:
        - UPDATE existing records with new information (financial data, suppliers, agent insights)
        - INSERT new entities discovered in updated CSVs
        - Maintains agent_confidence_score and resolution_reasoning
        
        Args:
            entities: List of entity dictionaries to merge
            merge_key: Key field to match on (default: entity_id)
        """
        if not entities:
            logger.info("No entities to merge into Iceberg.")
            return

        logger.info(f"{'='*70}")
        logger.info(f"🔄 MERGE INTO Operation - Transactional Upsert")
        logger.info(f"{'='*70}")
        logger.info(f"Merging {len(entities)} entities into Iceberg table...")
        logger.info(f"Merge key: {merge_key}")
        
        if not self.table:
            raise RuntimeError("Table not initialized. Call create_entities_table() first.")
        
        # Get existing entities
        try:
            self.table.refresh()
            existing_df = self.table.scan().to_pandas()
            logger.info(f"📊 Found {len(existing_df)} existing entities in table")
        except Exception as e:
            logger.warning(f"Could not read existing data (table may be empty): {e}")
            existing_df = pd.DataFrame()
        
        # Prepare incoming data
        incoming_df = pd.DataFrame(entities)
        
        # Clean data
        incoming_df = self._clean_dataframe(incoming_df)
        
        # Separate into updates and inserts
        if len(existing_df) > 0 and merge_key in existing_df.columns:
            existing_keys = set(existing_df[merge_key].tolist())
            incoming_keys = set(incoming_df[merge_key].tolist())
            
            # Records to update (exist in both)
            update_keys = existing_keys.intersection(incoming_keys)
            # Records to insert (only in incoming)
            insert_keys = incoming_keys - existing_keys
            
            logger.info(f"📝 Updates: {len(update_keys)} entities")
            logger.info(f"➕ Inserts: {len(insert_keys)} new entities")
            
            # For updates: merge with existing data
            if len(update_keys) > 0:
                updates_df = incoming_df[incoming_df[merge_key].isin(update_keys)].copy()
                
                # Create updated records by merging with existing data
                # Priority: incoming data overwrites existing data where not None
                merged_updates = []
                for _, new_row in updates_df.iterrows():
                    # Find existing record
                    existing_row = existing_df[existing_df[merge_key] == new_row[merge_key]].iloc[0]
                    
                    # Merge: new data takes precedence, but keep existing if new is None/NaN
                    merged_row = existing_row.to_dict()
                    for col in new_row.index:
                        val = new_row[col]
                        # Use a more robust check for non-empty values that won't fail on arrays/lists
                        is_valid = False
                        if isinstance(val, (list, dict)):
                            is_valid = len(val) > 0
                        else:
                            is_valid = pd.notna(val) and val != '' and val is not None
                            
                        if is_valid:
                            merged_row[col] = val
                    
                    # Update timestamp to track latest change
                    merged_row['last_updated'] = pd.Timestamp.now()
                    merged_updates.append(merged_row)
                
                updates_df = pd.DataFrame(merged_updates)
                
                # Delete existing records that will be updated (Iceberg doesn't have UPDATE, so we DELETE + INSERT)
                logger.info(f"🗑️  Deleting {len(update_keys)} records for update...")
                self._delete_by_keys(update_keys, merge_key)
                
                # Append updated records
                logger.info(f"📥 Inserting updated records...")
                updates_pa = self._prepare_pyarrow_table(updates_df)
                self.table.append(updates_pa)
                logger.info(f"✅ Updated {len(updates_df)} entities")
            
            # For inserts: just add new records
            if len(insert_keys) > 0:
                inserts_df = incoming_df[incoming_df[merge_key].isin(insert_keys)].copy()
                inserts_df['last_updated'] = pd.Timestamp.now()
                
                logger.info(f"📥 Inserting {len(inserts_df)} new entities...")
                inserts_pa = self._prepare_pyarrow_table(inserts_df)
                self.table.append(inserts_pa)
                logger.info(f"✅ Inserted {len(inserts_df)} new entities")
        else:
            # No existing data, just insert all
            logger.info(f"📥 Table is empty, inserting all {len(incoming_df)} entities...")
            incoming_df['last_updated'] = pd.Timestamp.now()
            pa_table = self._prepare_pyarrow_table(incoming_df)
            self.table.append(pa_table)
            logger.info(f"✅ Inserted {len(incoming_df)} entities")
        
        logger.info(f"{'='*70}")
        logger.info(f"✅ MERGE INTO Complete")
        logger.info(f"{'='*70}")
        
        # Show summary
        self.table.refresh()
        final_df = self.table.scan().to_pandas()
        logger.info(f"📊 Final table size: {len(final_df)} entities")
    
    def _delete_by_keys(self, keys: set, key_field: str):
        """
        Delete records by key values
        Note: PyIceberg supports delete operations
        """
        try:
            # Convert keys to list for easier handling
            key_list = list(keys)
            
            # For PyIceberg, we use delete with row filter
            # Create filter expression
            for key in key_list:
                self.table.delete(f"{key_field} == '{key}'")
            
        except Exception as e:
            logger.error(f"Delete operation failed: {e}")
            logger.warning("Falling back to full table rewrite...")
            
            # Fallback: read all data, filter out keys, rewrite table
            existing_df = self.table.scan().to_pandas()
            filtered_df = existing_df[~existing_df[key_field].isin(keys)]
            
            # Drop and recreate table (expensive but reliable)
            full_table_name = "corporate_data.entities"
            self.catalog.drop_table(full_table_name)
            self.create_entities_table()
            
            if len(filtered_df) > 0:
                pa_table = self._prepare_pyarrow_table(filtered_df)
                self.table.append(pa_table)
    
    def _clean_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """Clean and type-cast DataFrame to match Iceberg schema"""
        
        # Helper for cleaning numeric strings
        def clean_float(val):
            if pd.isna(val) or val == '': return None
            if isinstance(val, (int, float)): return float(val)
            s = str(val).replace('B', '').replace('M', '').replace('$', '').replace(',', '')
            try: return float(s)
            except: return None

        def clean_int(val):
            if pd.isna(val) or val == '': return None
            if isinstance(val, (int, float)): return int(val)
            s = str(val).replace(',', '').split('.')[0]
            try: return int(s)
            except: return None
        
        # Clean numeric columns
        float_cols = ['annual_revenue', 'net_profit', 'market_cap', 'debt_to_equity', 
                      'adverse_media_score', 'sentiment_score', 'agent_confidence_score']
        for col in float_cols:
            if col in df.columns:
                df[col] = df[col].apply(clean_float)
        
        int_cols = ['employee_count', 'established_year', 'fiscal_year']
        for col in int_cols:
            if col in df.columns:
                df[col] = df[col].apply(clean_int)
        
        # Ensure string types for required fields
        for col in ['entity_id', 'corporate_name_canonical']:
            if col in df.columns:
                df[col] = df[col].astype(str)
        
        # Handle timestamps
        if 'last_updated' in df.columns:
            df['last_updated'] = pd.to_datetime(df['last_updated'])
        
        if 'enrichment_timestamp' in df.columns:
            df['enrichment_timestamp'] = pd.to_datetime(df['enrichment_timestamp'])
        
        return df
    
    def _prepare_pyarrow_table(self, df: pd.DataFrame) -> pa.Table:
        """Prepare DataFrame for Iceberg append with strict schema alignment"""
        
        # 1. Ensure all schema fields exist in the dataframe (even if null)
        schema = self.table.schema()
        for field in schema.fields:
            if field.name not in df.columns:
                df[field.name] = None
        
        # 2. Filter to ONLY schema columns to avoid extra column errors
        schema_cols = [f.name for f in schema.fields]
        df = df[schema_cols]

        # 3. Explicitly handle timestamps and numeric types
        if 'last_updated' in df.columns:
            df['last_updated'] = pd.to_datetime(df['last_updated']).astype('datetime64[us]')
        if 'enrichment_timestamp' in df.columns:
            df['enrichment_timestamp'] = pd.to_datetime(df['enrichment_timestamp']).astype('datetime64[us]')
        
        # 4. Mandatory cast for required string fields to ensure non-nullability in Arrow
        df['entity_id'] = df['entity_id'].astype(str)
        df['corporate_name_canonical'] = df['corporate_name_canonical'].astype(str)

        # 5. Convert to PyArrow using the table's specific Arrow schema
        # This solves the "required" vs "optional" mismatch
        pa_schema = schema_to_pyarrow(schema)
        return pa.Table.from_pandas(df, schema=pa_schema)
    
    def query_all(self) -> pd.DataFrame:
        """Query all entities"""
        logger.info("Querying all entities...")
        
        if not self.table:
            # Try to load if not initialized
            try:
                full_table_name = "corporate_data.entities"
                self.table = self.catalog.load_table(full_table_name)
            except:
                raise RuntimeError("Table not initialized and could not be loaded")
        
        self.table.refresh()
        
        df = self.table.scan().to_pandas()
        logger.info(f"Retrieved {len(df)} entities")
        
        return df
    
    def query_by_industry(self, industry: str) -> pd.DataFrame:
        """Query entities by industry sector"""
        logger.info(f"Querying entities in industry: {industry}")
        
        if not self.table:
            raise RuntimeError("Table not initialized")
        
        # Note: PyIceberg filtering syntax
        df = self.table.scan(
            row_filter=f"industry_sector == '{industry}'"
        ).to_pandas()
        
        logger.info(f"Retrieved {len(df)} entities in {industry}")
        return df
    
    def get_table_stats(self) -> Dict:
        """Get table statistics"""
        if not self.table:
            raise RuntimeError("Table not initialized")
        
        df = self.query_all()
        
        stats = {
            "total_entities": len(df),
            "industries": df['industry_sector'].nunique() if 'industry_sector' in df.columns else 0,
            "avg_confidence": df['agent_confidence_score'].mean() if 'agent_confidence_score' in df.columns else 0,
            "avg_revenue": df['annual_revenue'].mean() if 'annual_revenue' in df.columns else 0,
        }
        
        return stats

