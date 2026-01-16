import logging
import time
import asyncio
from datetime import datetime
from typing import List, Dict, Any, Callable
from src.ingestion.data_version_manager import ParquetDataLoader
from src.agents.langchain_agent import QuinnAgent
from src.agents.enrichment_agent import EnrichmentAgent
from src.storage.vector_db import VectorDBManager
from src.storage.iceberg_manager import IcebergManager
from src.storage.postgres_manager import PostgresManager
from src.config.settings import settings
import json
import requests
import re

logger = logging.getLogger("waterfall")

class WaterfallPipeline:
    """Orchestrates tasks in a strict sequential waterfall"""
    
    def __init__(self, log_callback=None):
        self.steps = [
            {"id": "ingest", "name": "Data Ingestion & Versioning", "status": "pending", "message": "Waiting..."},
            {"id": "resolve", "name": "AI Entity Resolution", "status": "pending", "message": "Waiting..."},
            {"id": "enrich", "name": "External Market Enrichment", "status": "pending", "message": "Waiting..."},
            {"id": "sink", "name": "Vector & RDBMS Storage", "status": "pending", "message": "Waiting..."}
        ]
        self.log_callback = log_callback
        self.status = "IDLE"
        self.current_step_index = 0
        self.should_stop = False

    def _update_step(self, step_id: str, status: str, message: str = None):
        for step in self.steps:
            if step["id"] == step_id:
                step["status"] = status
                if message: step["message"] = message
        
        self.log_callback({
            "type": "progress",
            "steps": self.steps,
            "current_idx": self.current_step_index,
            "log": message
        })

    def _normalize_name(self, name: str) -> str:
        """Robust normalization for Layer 1 clustering (Non-AI)"""
        if not name: return ""
        # Lowercase, remove legal suffixes, remove special chars
        s = name.lower().strip()
        s = re.sub(r'\b(inc|corp|ltd|llc|corporation|incorporated|limited|the|company|and)\b', '', s)
        s = re.sub(r'[^a-z0-9]', '', s)
        return s

    def run_sync(self, limit: int = 5):
        """Main waterfall execution logic with configurable limit"""
        print(f"🚀 WATERFALL STARTED (limit={limit})")
        self.status = "RUNNING"
        self.current_step_index = 0
        
        try:
            # --- STEP 1: INGESTION ---
            logger.info("Step 1: Ingestion")
            self._update_step("ingest", "running", "Processing CSVs to Parquet...")
            loader = ParquetDataLoader()
            loader.initialize_from_csv()
            sc_df, fin_df = loader.load_all()
            self._update_step("ingest", "success", f"Loaded {len(sc_df)} source records")
            
            # --- STEP 2: RESOLUTION (Hierarchy Analytics) ---
            self.current_step_index = 1
            self._update_step("resolve", "running", "Processing Hierarchy & ID Clustering...")
            agent = QuinnAgent()
            pg = PostgresManager()
            pg.connect()
            
            # Map for ID-based clusters: id -> { 'sc': [], 'fin': [], 'names': set() }
            id_clusters = {}
            # Map for name-based fallback clusters: norm_name -> { 'sc': [], 'fin': [], 'names': set() }
            name_clusters = {}

            logger.info("🛠️ Phase 1: ID-First Clustering (Parquet Anchors)")
            
            # 1. Process Supply Chain records
            for _, row in sc_df.iterrows():
                rec = row.to_dict()
                name = str(rec.get('corporate_name_s1', ''))
                eid = rec.get('static_entity_id')
                
                if eid:
                    if eid not in id_clusters: id_clusters[eid] = {'sc': [], 'fin': [], 'names': set()}
                    id_clusters[eid]['sc'].append(rec)
                    id_clusters[eid]['names'].add(name)
                else:
                    norm = self._normalize_name(name)
                    if norm not in name_clusters: name_clusters[norm] = {'sc': [], 'fin': [], 'names': set()}
                    name_clusters[norm]['sc'].append(rec)
                    name_clusters[norm]['names'].add(name)

            # 2. Process Financial records
            from difflib import SequenceMatcher
            def is_fuzzy_match(s1, s2):
                return SequenceMatcher(None, s1, s2).ratio() > 0.7

            for _, row in fin_df.iterrows():
                rec = row.to_dict()
                name = str(rec.get('corporate_name_s2', ''))
                eid = rec.get('static_entity_id')
                
                if eid:
                    if eid not in id_clusters: id_clusters[eid] = {'sc': [], 'fin': [], 'names': set()}
                    id_clusters[eid]['fin'].append(rec)
                    id_clusters[eid]['names'].add(name)
                else:
                    norm = self._normalize_name(name)
                    # Check in existing name_clusters first
                    matched_key = None
                    if norm in name_clusters: matched_key = norm
                    else:
                        for k in name_clusters.keys():
                            if k in norm or norm in k or is_fuzzy_match(k, norm):
                                matched_key = k
                                break
                    
                    if not matched_key:
                        name_clusters[norm] = {'sc': [], 'fin': [], 'names': set()}
                        matched_key = norm
                    
                    name_clusters[matched_key]['fin'].append(rec)
                    name_clusters[matched_key]['names'].add(name)

            # 3. Merge Clusters & AI Verification
            all_clusters = []
            for eid, c in id_clusters.items():
                all_clusters.append({'id': eid, 'cluster': c})
            for norm, c in name_clusters.items():
                all_clusters.append({'id': None, 'cluster': c})

            logger.info(f"🧠 Layer 1 generated {len(all_clusters)} candidate clusters. Starting AI Reasoning...")
            self._update_step("resolve", "running", f"Layer 2: AI Reasoning on {len(all_clusters)} clusters...")
            resolved = []
            
            # Limit processing
            target_clusters = all_clusters[:limit]
            for idx, item in enumerate(target_clusters):
                if self.should_stop: return
                cluster = item['cluster']
                fixed_id = item['id']
                names = list(cluster['names'])
                
                self._update_step("resolve", "running", f"({idx+1}/{len(target_clusters)}) Identifying Parent: {', '.join(names[:2])}...")
                
                try:
                    # AI determines the Golden Parent (Waterfall Top)
                    res = agent.resolve_cluster([{"name": n} for n in names])
                    
                    if res.get("match") or len(names) == 1:
                        golden_name = res.get("canonical_name") or names[0]
                        final_id = fixed_id
                        
                        # Database Check if no fixed_id
                        if not final_id:
                            for n in names:
                                final_id = pg.get_id_by_name(n)
                                if final_id: break
                        
                        # Second fallback: lookup by golden name too
                        if not final_id:
                            final_id = pg.get_id_by_name(golden_name)
                            
                        # Final fallback: generate
                        if not final_id:
                            final_id = f"ENT-{hash(golden_name) % 1000000}"

                        # REGISTER HIERARCHY (Waterfall)
                        # Register all variations to this fixed ID
                        for n in names:
                            pg.register_alias(final_id, n, golden_name)
                        
                        # Register golden name as well
                        pg.register_alias(final_id, golden_name, golden_name)
                        
                        sc_data = cluster['sc'][0] if cluster['sc'] else {}
                        fin_data = cluster['fin'][0] if cluster['fin'] else {}

                        resolved.append({
                            "entity_id": final_id,
                            "canonical_name": golden_name,
                            "res": res,
                            "sc_record": sc_data,
                            "fin_record": fin_data,
                            "industry_sector": sc_data.get('industry_sector') or fin_data.get('industry_sector', 'Enterprise')
                        })
                        self._update_step("resolve", "running", f"✅ Waterfall Established: {golden_name}")
                except Exception as e:
                    logger.error(f"❌ AI Hierarchy failed for cluster {idx}: {e}")
                    time.sleep(1)

            logger.info(f"✨ Step 2 Finished. Synthesized {len(resolved)} Waterfall Hierarchies.")
            self._update_step("resolve", "success", f"Resolved {len(resolved)} Golden Master Entities")
            self.current_step_index = 2
            self._update_step("enrich", "running", "Searching for market intelligence...")
            
            # Use real Enrichment agent
            enricher = EnrichmentAgent()
            enriched = []
            for idx, r in enumerate(resolved):
                if self.should_stop:
                    logger.info("🛑 Pipeline stopped by user")
                    return
                
                name = r['canonical_name']
                self._update_step("enrich", "running", f"({idx+1}/{len(resolved)}) Deep Enrichment: {name}...")
                
                # Use the Static ID determined in resolution/ingestion
                ent_id = r.get('entity_id')
                
                ent = {
                    "entity_id": ent_id,
                    "corporate_name_canonical": name,
                    "industry_sector": r.get('industry_sector'),
                    "sc_data": r['sc_record'],
                    "fin_data": r['fin_record']
                }
                
                # Handle rate limits with a small sleep
                try:
                    res_enriched = enricher.enrich_entity(ent)
                    res_enriched['entity_id'] = ent_id
                    enriched.append(res_enriched)
                    self._update_step("enrich", "running", f"✅ Intelligence synthesized for {name}")
                except Exception as e:
                    logger.error(f"Failed to enrich {name}: {e}")
                    if "429" in str(e):
                        self._update_step("enrich", "running", f"⏳ Rate limit hit. Cooling down...")
                        time.sleep(10) # 10s cooldown
                        # Retry logic could be added here
                
            self._update_step("enrich", "success", "Acquired market intelligence")

            # --- STEP 4: SINK ---
            self.current_step_index = 3
            if not enriched:
                self._update_step("sink", "success", "Zero records resolved. Skipping storage sync.")
                self.status = "COMPLETED"
                return

            self._update_step("sink", "running", "Writing to vector & relational stores...")
            
            # Storage managers connect to localhost (Docker Desktop ports)
            self._update_step("sink", "running", "🛰️ Connecting to Milvus...")
            vdb = VectorDBManager()
            vdb.connect()
            vdb.create_collection()
            vdb.create_index()
            self._update_step("sink", "running", f"💾 Sinking {len(enriched)} records to Milvus...")
            vdb.insert_entities(enriched)
            
            self._update_step("sink", "running", "🐘 Connecting to PostgreSQL Master...")
            pg = PostgresManager()
            pg.connect()
            self._update_step("sink", "running", f"💾 Upserting {len(enriched)} records to Postgres...")
            pg.insert_entities(enriched)
            
            self._update_step("sink", "running", "❄️ Connecting to Iceberg Data Lake...")
            ice = IcebergManager()
            ice.connect()
            if not ice.table:
                self._update_step("sink", "running", "🏗️ Initializing Iceberg Namespace/Table...")
                ice.create_namespace()
                ice.create_entities_table()
                ice.table = ice.catalog.load_table("corporate_data.entities")
            
            self._update_step("sink", "running", "📝 Performing Iceberg ACID Merge...")
            ice.merge_entities(enriched)
            
            self._update_step("sink", "success", f"Records finalized across all 3 stores ({len(enriched)} total)")
            self.status = "COMPLETED"

        except Exception as e:
            logger.error(f"Waterfall failed: {e}")
            self.status = "FAILED"
            if self.current_step_index >= 0:
                self._update_step(self.steps[self.current_step_index]["id"], "error", str(e))
        finally:
            if self.status == "RUNNING":
                if self.should_stop:
                    self.status = "STOPPED"
                else:
                    self.status = "COMPLETED"
            
            # Final broadcast to reset UI buttons
            self.log_callback({
                "type": "progress",
                "steps": self.steps,
                "current_idx": -1,
                "is_running": False,
                "log": f"🏁 Mission {self.status}"
            })
            self.current_step_index = -1
