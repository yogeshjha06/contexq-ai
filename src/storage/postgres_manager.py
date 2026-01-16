"""
PostgreSQL Storage Manager
Provides a traditional relational storage layer for resolved entities
"""

import psycopg2
from psycopg2.extras import execute_values
import logging
from typing import List, Dict, Optional
import os

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class PostgresManager:
    """Manage PostgreSQL storage for persistent entity data"""
    
    def __init__(self):
        # Use environment variables with defaults for local development
        self.host = os.getenv("POSTGRES_HOST", "localhost")
        self.port = os.getenv("POSTGRES_PORT", "5432")
        self.user = os.getenv("POSTGRES_USER", "iceberg")
        self.password = os.getenv("POSTGRES_PASSWORD", "iceberg123")
        self.dbname = os.getenv("POSTGRES_DB", "iceberg_catalog")
        self.conn = None
        
        logger.info(f"Connecting to: {self.user}@{self.host}:{self.port}/{self.dbname}")

    def connect(self):
        """Connect to Postgres database"""
        logger.info(f"Connecting to Postgres at {self.host}:{self.port}")
        self.conn = psycopg2.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            dbname=self.dbname
        )
        self.conn.autocommit = True
        logger.info("Connected to Postgres")
        self.create_table() # Ensure schema is ready

    def create_table(self):
        """Create the entity tables if they don't exist"""
        queries = [
            """
            CREATE TABLE IF NOT EXISTS entity_master (
                entity_id VARCHAR(50) PRIMARY KEY,
                canonical_name VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS entity_aliases (
                id SERIAL PRIMARY KEY,
                alias_name VARCHAR(255) UNIQUE,
                entity_id VARCHAR(50) REFERENCES entity_master(entity_id),
                source_system VARCHAR(100)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS corporate_mapping (
                id SERIAL PRIMARY KEY,
                raw_name VARCHAR(255) UNIQUE,
                canonical_name VARCHAR(255),
                entity_id VARCHAR(50) REFERENCES entity_master(entity_id)
            );
            """,
            """
            CREATE TABLE IF NOT EXISTS resolved_entities (
                id SERIAL PRIMARY KEY,
                entity_id VARCHAR(50) UNIQUE REFERENCES entity_master(entity_id),
                corporate_name_canonical VARCHAR(255),
                industry_sector VARCHAR(100),
                annual_revenue FLOAT,
                market_sentiment VARCHAR(50),
                adverse_media_score FLOAT,
                agent_confidence_score FLOAT,
                resolution_reasoning TEXT,
                recent_developments JSONB,
                swot_analysis JSONB,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """
        ]
        
        with self.conn.cursor() as cur:
            for q in queries:
                cur.execute(q)
            
            # Migration: Ensure new columns and constraints exist
            # Note: PostgreSQL requires a unique constraint/index for ON CONFLICT
            migrations = [
                "ALTER TABLE resolved_entities ADD COLUMN IF NOT EXISTS recent_developments JSONB;",
                "ALTER TABLE resolved_entities ADD COLUMN IF NOT EXISTS swot_analysis JSONB;",
                "ALTER TABLE resolved_entities ADD COLUMN IF NOT EXISTS activity_regions VARCHAR(500);",
                # Ensure UNIQUE constraints exist for our ON CONFLICT clauses
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'resolved_entities_entity_id_key') THEN ALTER TABLE resolved_entities ADD CONSTRAINT resolved_entities_entity_id_key UNIQUE (entity_id); END IF; END $$;",
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'entity_aliases_alias_name_key') THEN ALTER TABLE entity_aliases ADD CONSTRAINT entity_aliases_alias_name_key UNIQUE (alias_name); END IF; END $$;",
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'corporate_mapping_raw_name_key') THEN ALTER TABLE corporate_mapping ADD CONSTRAINT corporate_mapping_raw_name_key UNIQUE (raw_name); END IF; END $$;",
                # New Intelligence Columns
                "ALTER TABLE resolved_entities ADD COLUMN IF NOT EXISTS brief_summary TEXT;",
                "ALTER TABLE resolved_entities ADD COLUMN IF NOT EXISTS llm_signature VARCHAR(150);"
            ]
            for m in migrations:
                try:
                    cur.execute(m)
                except Exception as e:
                    logger.warning(f"Migration step skipped: {e}")
                    self.conn.rollback() 
                
        logger.info("Postgres tables (master, aliases, resolved) and migrations verified")

    def get_existing_entity_ids(self) -> set:
        """Get set of all existing entity IDs to support diffing"""
        if not self.conn:
            self.connect()
        with self.conn.cursor() as cur:
            cur.execute("SELECT entity_id FROM entity_master")
            return {row[0] for row in cur.fetchall()}

    def get_id_by_name(self, name: str) -> Optional[str]:
        """Lookup entity ID by any known alias, raw name, or canonical name"""
        if not self.conn: self.connect()
        with self.conn.cursor() as cur:
            # 1. Check mapping table (Aliases/Raw Names)
            cur.execute("SELECT entity_id FROM corporate_mapping WHERE raw_name = %s", (name,))
            row = cur.fetchone()
            if row: return row[0]
            
            # 2. Check aliases table
            cur.execute("SELECT entity_id FROM entity_aliases WHERE alias_name = %s", (name,))
            row = cur.fetchone()
            if row: return row[0]

            # 3. Check master table (Canonical Names)
            cur.execute("SELECT entity_id FROM entity_master WHERE canonical_name = %s", (name,))
            row = cur.fetchone()
            if row: return row[0]

        return None

    def register_alias(self, entity_id: str, raw_name: str, canonical_name: str, force_update: bool = False):
        """Register a new name variation for an entity while ensuring Master record exists and name consistency"""
        if not self.conn: self.connect()
        
        with self.conn.cursor() as cur:
            # 1. Check if master record exists
            cur.execute("SELECT canonical_name FROM entity_master WHERE entity_id = %s", (entity_id,))
            row = cur.fetchone()
            
            if row:
                if force_update and row[0] != canonical_name:
                    logger.info(f"🔄 Force updating canonical name for {entity_id}: {row[0]} -> {canonical_name}")
                    cur.execute("UPDATE entity_master SET canonical_name = %s WHERE entity_id = %s", (canonical_name, entity_id))
                    safe_canonical = canonical_name
                else:
                    safe_canonical = row[0]
            else:
                # New master record
                safe_canonical = canonical_name or raw_name or "Unknown Entity"
                cur.execute(
                    "INSERT INTO entity_master (entity_id, canonical_name) VALUES (%s, %s)",
                    (entity_id, safe_canonical)
                )
            
            # 2. Register/Update mapping with the consistent canonical name
            cur.execute(
                "INSERT INTO corporate_mapping (raw_name, canonical_name, entity_id) VALUES (%s, %s, %s) ON CONFLICT (raw_name) DO UPDATE SET entity_id = EXCLUDED.entity_id, canonical_name = EXCLUDED.canonical_name",
                (raw_name, safe_canonical, entity_id)
            )
            
            # 3. Also sync to entity_aliases
            cur.execute(
                "INSERT INTO entity_aliases (alias_name, entity_id, source_system) VALUES (%s, %s, %s) ON CONFLICT (alias_name) DO NOTHING",
                (raw_name, entity_id, 'waterfall')
            )

    def sync_from_json(self, json_path: str = "data/master_links.json"):
        """Import all mappings from master_links.json into Postgres"""
        if not os.path.exists(json_path):
            return
            
        import json
        try:
            with open(json_path, 'r') as f:
                data = json.load(f)
            
            logger.info(f"💾 Syncing {len(data)} master entities from JSON to Postgres...")
            for entry in data:
                eid = entry['entity_id']
                c_name = entry['canonical_name']
                for alias in entry['aliases']:
                    self.register_alias(eid, alias, c_name, force_update=True)
            logger.info("✅ Persistence Sync Complete.")
        except Exception as e:
            logger.error(f"Failed to sync from JSON: {e}")

    def insert_entities(self, entities: List[Dict]):
        """Bulk insert entities into Postgres with Master/Alias/Detail separation"""
        if not entities:
            return

        with self.conn.cursor() as cur:
            # 1. Insert into Master
            master_query = """
            INSERT INTO entity_master (entity_id, canonical_name)
            VALUES %s
            ON CONFLICT (entity_id) DO UPDATE SET
                canonical_name = EXCLUDED.canonical_name,
                last_seen = CURRENT_TIMESTAMP;
            """
            master_data = [(e.get('entity_id'), e.get('corporate_name_canonical')) for e in entities]
            execute_values(cur, master_query, master_data)

            # 2. Insert Aliases
            alias_data = []
            for e in entities:
                eid = e.get('entity_id')
                if e.get('corporate_name_canonical'):
                    alias_data.append((e.get('corporate_name_canonical'), eid, 'canonical'))
            
            alias_query = """
            INSERT INTO entity_aliases (alias_name, entity_id, source_system)
            VALUES %s
            ON CONFLICT (alias_name) DO NOTHING;
            """
            if alias_data:
                execute_values(cur, alias_query, alias_data)

            # 3. Insert Resolved Details
            details_query = """
            INSERT INTO resolved_entities (
                entity_id, corporate_name_canonical, industry_sector, 
                annual_revenue, market_sentiment, adverse_media_score, 
                agent_confidence_score, resolution_reasoning,
                recent_developments, swot_analysis, activity_regions,
                brief_summary, llm_signature
            ) VALUES %s
            ON CONFLICT (entity_id) DO UPDATE SET
                corporate_name_canonical = EXCLUDED.corporate_name_canonical,
                industry_sector = EXCLUDED.industry_sector,
                annual_revenue = EXCLUDED.annual_revenue,
                market_sentiment = EXCLUDED.market_sentiment,
                adverse_media_score = EXCLUDED.adverse_media_score,
                agent_confidence_score = EXCLUDED.agent_confidence_score,
                recent_developments = EXCLUDED.recent_developments,
                swot_analysis = EXCLUDED.swot_analysis,
                activity_regions = EXCLUDED.activity_regions,
                brief_summary = EXCLUDED.brief_summary,
                llm_signature = EXCLUDED.llm_signature,
                last_updated = CURRENT_TIMESTAMP;
            """
            
            import json
            details_data = [
                (
                    e.get('entity_id'),
                    e.get('corporate_name_canonical'),
                    e.get('industry_sector'),
                    float(e.get('annual_revenue', 0.0)) if e.get('annual_revenue') else 0.0,
                    e.get('market_sentiment'),
                    e.get('adverse_media_score'),
                    e.get('agent_confidence_score'),
                    e.get('resolution_reasoning'),
                    json.dumps(e.get('recent_developments', [])),
                    json.dumps(e.get('swot_analysis', {})),
                    e.get('activity_regions'),
                    e.get('brief_summary'),
                    e.get('llm_signature')
                ) for e in entities
            ]
            execute_values(cur, details_query, details_data)
            
        logger.info(f"Upserted {len(entities)} entities into Master/Alias/Resolved tables")

    def prune(self):
        """Truncate all core data tables to start clean"""
        if not self.conn: self.connect()
        logger.info("Pruning all PostgreSQL entity tables...")
        with self.conn.cursor() as cur:
            # Cascade ensures we clear everything in correct order
            cur.execute("TRUNCATE TABLE resolved_entities, corporate_mapping, entity_aliases, entity_master RESTART IDENTITY CASCADE")
        logger.info("Prune complete.")
