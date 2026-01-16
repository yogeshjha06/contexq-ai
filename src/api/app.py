import asyncio
import json
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional
from src.api.worker import WaterfallPipeline
from src.storage.postgres_manager import PostgresManager
from src.agents.langchain_agent import QuinnAgent
from src.agents.enrichment_agent import EnrichmentAgent
from src.storage.vector_db import VectorDBManager
from src.otel import init_otel, trace_function, get_tracer

# Initialize OpenTelemetry
init_otel()
tracer = get_tracer()

app = FastAPI(title="ContexQ Local Mission Control")

@app.on_event("startup")
async def startup_event():
    """Sync persistence file to DB on startup"""
    try:
        from src.storage.postgres_manager import PostgresManager
        pg = PostgresManager()
        pg.connect()
        pg.sync_from_json()
        print("✅ Startup Sync Complete.")
    except Exception as e:
        print(f"❌ Startup Sync Failed: {e}")

def broadcast_log(data: dict):
    """Callback for pipeline progress - handles thread-safe broadcasting"""
    if not state.loop:
        return
    
    # Inject global state
    data["is_running"] = state.is_running
    msg = json.dumps(data)
    print(f"📡 Broadcasting progress: step_idx={data.get('current_idx')}")
    for ws in state.websockets:
        asyncio.run_coroutine_threadsafe(ws.send_text(msg), state.loop)

class AppState:
    def __init__(self):
        self.is_running = False
        self.pipeline = None
        self.websockets = []
        self.current_job_id = None
        self.loop = None

state = AppState()

class TriggerRequest(BaseModel):
    limit: int = 5

class EnrichTriggerRequest(BaseModel):
    entity_id: str
    canonical_name: str

@app.on_event("startup")
async def startup():
    state.loop = asyncio.get_running_loop()
    print("✅ Mission Control Event Loop Captured")

@app.post("/stop")
async def stop_mission():
    if state.pipeline:
        state.pipeline.should_stop = True
        state.is_running = False
        return {"status": "stopping"}
    return {"status": "nothing_to_stop"}

@app.post("/force-reset")
async def force_reset():
    state.is_running = False
    if state.pipeline:
        state.pipeline.should_stop = True
    state.pipeline = None
    return {"status": "reset_complete"}

@app.post("/system/prune")
async def prune_system():
    """Wipe all data from Postgres and Milvus to start clean"""
    try:
        from src.storage.postgres_manager import PostgresManager
        from src.storage.vector_db import VectorDBManager
        
        # 1. Prune Postgres
        pg = PostgresManager()
        pg.connect()
        pg.prune()
        
        # 2. Prune Milvus
        vdb = VectorDBManager()
        vdb.connect()
        vdb.prune()
        
        return {"status": "success", "message": "System purged and ready for fresh ingest."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/resolve/clear")
async def clear_resolutions():
    """Clear only resolution-related data (Master Log and DB Mappings)"""
    try:
        from src.storage.postgres_manager import PostgresManager
        import os
        
        # 1. Clear database tables
        pg = PostgresManager()
        pg.connect()
        with pg.conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE corporate_mapping, entity_aliases, entity_master CASCADE")
        pg.conn.commit()
        
        # 2. Clear persistence file
        if os.path.exists("data/master_links.json"):
            os.remove("data/master_links.json")
            
        return {"status": "success", "message": "Resolution data cleared successfully."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/resolve/delete")
async def delete_mapping(raw_name: str):
    """Delete a specific raw name mapping from both DB and JSON"""
    try:
        from src.storage.postgres_manager import PostgresManager
        import json
        import os
        
        # 1. Delete from Postgres
        pg = PostgresManager()
        pg.connect()
        with pg.conn.cursor() as cur:
            cur.execute("DELETE FROM corporate_mapping WHERE raw_name = %s", (raw_name,))
        pg.conn.commit()
        
        # 2. Delete from Master JSON
        master_log_path = "data/master_links.json"
        if os.path.exists(master_log_path):
            with open(master_log_path, 'r') as f:
                data = json.load(f)
            
            # Remove raw_name from any entry's aliases
            for entry in data:
                if raw_name in entry['aliases']:
                    entry['aliases'].remove(raw_name)
                    
            # Cleanup entries with no aliases (optional, but clean)
            data = [e for e in data if e['aliases']]
            
            with open(master_log_path, 'w') as f:
                json.dump(data, f, indent=2)
                
        return {"status": "success", "message": f"Mapping for {raw_name} removed."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.post("/trigger")
async def trigger(req: TriggerRequest):
    if state.is_running:
        return {"status": "already_running"}
    
    # Reset existing pipeline state if needed
    state.is_running = True
    state.pipeline = WaterfallPipeline(log_callback=broadcast_log)
    
    def run():
        try:
            print("🧵 Starting background thread...")
            state.pipeline.run_sync(limit=req.limit)
        except Exception as e:
            print(f"❌ Pipeline Thread Error: {e}")
        finally:
            state.is_running = False
            state.current_job_id = None
            print("🧵 Background thread complete.")
    
    asyncio.create_task(asyncio.to_thread(run))
    return {"status": "started"}

class ChatRequest(BaseModel):
    message: str
    history: list = []

@app.get("/query/search-companies")
async def search_companies(q: str):
    """Fuzzy search for companies across mapping and master tables"""
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        # Search in mapping (raw names) and master (canonical)
        query = """
        SELECT DISTINCT e.entity_id, e.corporate_name_canonical 
        FROM resolved_entities e
        LEFT JOIN corporate_mapping m ON e.entity_id = m.entity_id
        WHERE e.corporate_name_canonical ILIKE %s 
           OR m.raw_name ILIKE %s
        LIMIT 10
        """
        like_q = f"%{q}%"
        cur.execute(query, (like_q, like_q))
        columns = [desc[0] for desc in cur.description]
        results = [dict(zip(columns, row)) for row in cur.fetchall()]
        
        # Add a special check: if search for "Alphabet" show "Google" if they are linked
        return results

class IngestRequest(BaseModel):
    filename: str
    data_type: str # 'financial' or 'supply_chain'

@app.post("/ingest")
async def ingest_csv(req: IngestRequest):
    """Convert uploaded CSV to versioned Parquet based on user-defined type"""
    from src.ingestion.data_version_manager import DataVersionManager
    from pathlib import Path
    import os
    
    manager = DataVersionManager()
    try:
        parquet_path, is_new = manager.process_csv_to_parquet(req.filename, req.data_type)
        
        # Delete the raw CSV file after successful processing
        raw_file_path = Path("data/raw") / req.filename
        if raw_file_path.exists():
            os.remove(raw_file_path)
            print(f"✓ Cleaned up raw file: {raw_file_path}")
        
        return {
            "status": "success",
            "parquet_path": str(parquet_path),
            "is_new_version": is_new,
            "type": req.data_type
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": str(e)}

@app.get("/versions")
async def get_versions():
    """List all tracked data versions across all sources"""
    from src.ingestion.data_version_manager import DataVersionManager
    manager = DataVersionManager()
    return manager.get_version_history()

@app.delete("/versions/{source}/{version}")
async def delete_version(source: str, version: int):
    """Delete a specific version of data"""
    from src.ingestion.data_version_manager import DataVersionManager
    manager = DataVersionManager()
    success = manager.delete_version(source, version)
    if success:
        return {"status": "success", "message": f"Deleted {source} v{version}"}
    return {"status": "error", "message": "Version not found"}

@app.get("/versions/{source}/{version}/data")
async def get_version_data(source: str, version: int):
    """Preview data from a specific version"""
    from src.ingestion.data_version_manager import DataVersionManager
    manager = DataVersionManager()
    history = manager.get_version_history(source).get(source, [])
    target = next((v for v in history if v['version'] == version), None)
    
    if not target:
        return {"status": "error", "message": "Version not found"}
        
    import pandas as pd
    try:
        df = pd.read_parquet(target['parquet_path'])
        # Return first 50 rows for preview
        return {
            "status": "success",
            "columns": list(df.columns),
            "data": json.loads(df.head(50).to_json(orient='records')),
            "total_rows": len(df)
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}

class MLMatchRequest(BaseModel):
    financial_version: int
    supply_chain_version: int

@app.post("/resolve/ml-match")
async def ml_match_entities(req: MLMatchRequest):
    """
    ML-based entity matching between financial and supply chain data versions.
    Uses fuzzy string matching and similarity algorithms to detect potential matches.
    """
    from src.ingestion.data_version_manager import DataVersionManager
    from difflib import SequenceMatcher
    import pandas as pd
    
    manager = DataVersionManager()
    
    try:
        # Get version history
        versions = manager.get_version_history()
        
        # Find the specified versions
        financial_versions = versions.get('financial', [])
        supply_chain_versions = versions.get('supply_chain', [])
        
        financial_ver = next((v for v in financial_versions if v['version'] == req.financial_version), None)
        supply_chain_ver = next((v for v in supply_chain_versions if v['version'] == req.supply_chain_version), None)
        
        if not financial_ver or not supply_chain_ver:
            return {"status": "error", "message": "One or both versions not found"}
        
        # Load the data
        df_financial = pd.read_parquet(financial_ver['parquet_path'])
        df_supply_chain = pd.read_parquet(supply_chain_ver['parquet_path'])
        
        # Perform ML matching
        matches = []
        
        # Helper function to calculate similarity
        def similarity(a, b):
            """Calculate similarity score between two strings"""
            a_clean = str(a).lower().strip()
            b_clean = str(b).lower().strip()
            
            # Remove common suffixes
            for suffix in [' inc', ' inc.', ' corp', ' corp.', ' llc', ' co', ' co.', ' ltd', ' ltd.', ' company', ' the']:
                a_clean = a_clean.replace(suffix, '')
                b_clean = b_clean.replace(suffix, '')
            
            # Calculate sequence matcher ratio
            return SequenceMatcher(None, a_clean, b_clean).ratio()
        
        # Match each supply chain record with financial records
        for _, sc_row in df_supply_chain.iterrows():
            sc_name = sc_row.get('corporate_name_s1', '')
            
            best_match = None
            best_score = 0.0
            
            for _, fin_row in df_financial.iterrows():
                fin_name = fin_row.get('corporate_name_s2', '')
                score = similarity(sc_name, fin_name)
                
                if score > best_score and score > 0.5:  # Threshold of 50%
                    best_score = score
                    best_match = fin_row
            
            if best_match is not None:
                # Determine suggested canonical name (use the longer, more formal name)
                suggested_canonical = sc_name if len(sc_name) > len(best_match['corporate_name_s2']) else best_match['corporate_name_s2']
                
                # Determine match reason
                if best_score > 0.9:
                    reason = "Exact Match"
                elif best_score > 0.7:
                    reason = "High Similarity"
                else:
                    reason = "Moderate Similarity"
                
                matches.append({
                    "supply_chain": json.loads(pd.Series(sc_row).to_json()),
                    "financial": json.loads(pd.Series(best_match).to_json()),
                    "confidence": round(float(best_score), 3),
                    "reason": reason,
                    "suggested_canonical": suggested_canonical
                })
        
        # Sort by confidence (highest first)
        matches.sort(key=lambda x: x['confidence'], reverse=True)
        
        return {
            "status": "success",
            "matches": matches,
            "total_matches": len(matches),
            "financial_version": req.financial_version,
            "supply_chain_version": req.supply_chain_version
        }
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": str(e)}

@app.post("/query/chat")
@trace_function("quinn_chat")
async def chat_intelligence(req: ChatRequest):
    """Quinn AI Chat - Auto-detects companies and fetches Truth Table data"""
    agent = QuinnAgent()
    
    try:
        result = agent.strategic_chat(req.message, req.history)
        return result
    except Exception as e:
        logger.error(f"Chat error: {e}")
        return {
            "answer": "I encountered an error. Please try again.",
            "needs_chart": False
        }

@app.get("/resolve/candidates")
async def get_resolution_candidates():
    """Fetch potential entity matches for human-in-the-loop mapping"""
    from src.ingestion.data_version_manager import ParquetDataLoader
    loader = ParquetDataLoader()
    pg = PostgresManager()
    pg.connect()
    
    try:
        sc, fin = loader.load_all()
        
        # Get already mapped raw names
        with pg.conn.cursor() as cur:
            cur.execute("SELECT raw_name FROM corporate_mapping")
            mapped_names = {row[0].lower() for row in cur.fetchall()}
            
        candidates = []
        
        # Simple fuzzy/exact detection of unmapped potential links
        # For demo, just return records that aren't fully mapped yet or have similarities
        # In a real app, this would use the ML logic to suggest links
        
        for _, s_row in sc.iterrows():
            s_name = str(s_row.get('corporate_name_s1', ''))
            if s_name.lower() in mapped_names: continue
            
            # Find potential matches in financial data
            for _, f_row in fin.iterrows():
                f_name = str(f_row.get('corporate_name_s2', ''))
                
                # Simple heuristic: exact match or contains
                if s_name.lower() == f_name.lower() or s_name.lower() in f_name.lower() or f_name.lower() in s_name.lower():
                    candidates.append({
                        "supply_chain": s_row.to_dict(),
                        "financial": f_row.to_dict(),
                        "reason": "Name Similarity"
                    })
                    break
        
        return candidates
    except Exception as e:
        return {"error": str(e)}

class LinkRequest(BaseModel):
    raw_name: str
    canonical_name: str
    entity_id: Optional[str] = None
    data_source: str # 'supply_chain' or 'financial'
    financial_version: Optional[int] = None
    supply_chain_version: Optional[int] = None

class RenameRequest(BaseModel):
    entity_id: str
    new_name: str

@app.post("/resolve/rename")
async def rename_entity(req: RenameRequest):
    """Correct a canonical name for an existing entity ID"""
    from src.storage.postgres_manager import PostgresManager
    import json
    import os
    
    pg = PostgresManager()
    pg.connect()
    
    # 1. Update Postgres
    pg.register_alias(req.entity_id, "", req.new_name, force_update=True)
    
    # 2. Update Master JSON
    master_log_path = "data/master_links.json"
    if os.path.exists(master_log_path):
        with open(master_log_path, 'r') as f:
            data = json.load(f)
        
        for entry in data:
            if entry['entity_id'] == req.entity_id:
                entry['canonical_name'] = req.new_name
                break
        
        with open(master_log_path, 'w') as f:
            json.dump(data, f, indent=2)
            
    return {"status": "success", "new_name": req.new_name}

@app.get("/resolve/search-names")
async def search_names(query: str, financial_version: int, supply_chain_version: int, source: Optional[str] = None):
    """Search for company names in specific Parquet versions for autocomplete"""
    from src.ingestion.data_version_manager import DataVersionManager
    import pandas as pd
    
    manager = DataVersionManager()
    versions = manager.get_version_history()
    
    names = set()
    
    try:
        # Load financial names if requested or if no source specified
        if source is None or source == 'financial':
            fin_v = next((v for v in versions.get('financial', []) if v['version'] == financial_version), None)
            if fin_v:
                df = pd.read_parquet(fin_v['parquet_path'], columns=['corporate_name_s2'])
                names.update(df['corporate_name_s2'].dropna().tolist())
            
        # Load supply chain names if requested or if no source specified
        if source is None or source == 'supply_chain':
            sc_v = next((v for v in versions.get('supply_chain', []) if v['version'] == supply_chain_version), None)
            if sc_v:
                df = pd.read_parquet(sc_v['parquet_path'], columns=['corporate_name_s1'])
                names.update(df['corporate_name_s1'].dropna().tolist())
            
        # Filter by query
        filtered = [name for name in names if query.lower() in name.lower()]
        return sorted(filtered)[:10]  # Limit to 10 results
        
    except Exception as e:
        print(f"Error searching names: {e}")
        return []

@app.get("/resolve/master-links")
async def get_master_links():
    """Retrieve all saved human-approved mappings from the JSON master log"""
    import json
    import os
    path = "data/master_links.json"
    if not os.path.exists(path):
        return []
    try:
        with open(path, 'r') as f:
            return json.load(f)
    except:
        return []

@app.post("/resolve/link")
async def resolve_link(req: LinkRequest):
    """Link a raw name to a canonical entity (HITL) and save to JSON master log"""
    from src.storage.postgres_manager import PostgresManager
    import json
    import os
    from datetime import datetime
    
    pg = PostgresManager()
    pg.connect()
    
    # Generate ID from the canonical name PROVIDED BY USER to ensure it's fresh if name changes
    import hashlib
    h = hashlib.sha256(req.canonical_name.upper().encode()).hexdigest()
    entity_id = f"ENT-{h[:8].upper()}"
            
    # 1. Register in Postgres - FORCE the user's canonical name choice
    pg.register_alias(entity_id, req.raw_name, req.canonical_name, force_update=True)
    
    # 2. Save to Master JSON Log
    master_log_path = "data/master_links.json"
    master_data = []
    if os.path.exists(master_log_path):
        try:
            with open(master_log_path, 'r') as f:
                master_data = json.load(f)
        except:
            master_data = []
            
    # Find or create entry for this entity
    entry = next((e for e in master_data if e['entity_id'] == entity_id), None)
    if not entry:
        entry = {
            "entity_id": entity_id,
            "canonical_name": req.canonical_name,
            "job_run_date": datetime.now().isoformat(),
            "financial_version": req.financial_version,
            "supply_chain_version": req.supply_chain_version,
            "aliases": []
        }
        master_data.append(entry)
    
    # Ensure canonical name is updated in JSON if user changed it for this ID
    entry['canonical_name'] = req.canonical_name
    
    if req.raw_name not in entry['aliases']:
        entry['aliases'].append(req.raw_name)
        entry['last_updated'] = datetime.now().isoformat()
    
    # Save back to JSON
    with open(master_log_path, 'w') as f:
        json.dump(master_data, f, indent=2)
        
    return {"status": "success", "entity_id": entity_id, "master_file": master_log_path}

@app.get("/resolve/waterfall")
async def get_waterall(canonical_name: str):
    """Waterfall view: Canonical parent at top, aliases and raw source records below"""
    pg = PostgresManager()
    pg.connect()
    
    entity_id = pg.get_id_by_name(canonical_name)
    if not entity_id:
        return {"error": "Canonical name not found"}
        
    with pg.conn.cursor() as cur:
        # 1. Get Master info
        cur.execute("SELECT * FROM entity_master WHERE entity_id = %s", (entity_id,))
        master = dict(zip([d[0] for d in cur.description], cur.fetchone()))
        
        # 2. Get all aliases
        cur.execute("SELECT raw_name FROM corporate_mapping WHERE entity_id = %s", (entity_id,))
        aliases = [row[0] for row in cur.fetchall()]
        
        # 3. Get Enrichment (brief summary)
        cur.execute("SELECT brief_summary, industry_sector FROM resolved_entities WHERE entity_id = %s", (entity_id,))
        row = cur.fetchone()
        enrichment = dict(zip([d[0] for d in cur.description], row)) if row else {}
        
    return {
        "entity_id": entity_id,
        "canonical_name": master['canonical_name'],
        "summary": enrichment.get('brief_summary'),
        "sector": enrichment.get('industry_sector'),
        "aliases": aliases
    }

@app.post("/enrich/all")
async def run_full_enrichment(canonical_name: str):
    """Step 3: Scrape -> AI Synthesize -> Save"""
    agent = QuinnAgent()
    pg = PostgresManager()
    pg.connect()
    
    # 1. Scrape
    raw_data = agent.scrape_for_enrichment(canonical_name)
    
    # 2. AI Synthesis
    report = agent.generate_professional_report(canonical_name, raw_data)
    
    # 3. Save to DB
    entity_id = pg.get_id_by_name(canonical_name)
    if entity_id:
        with pg.conn.cursor() as cur:
            cur.execute("""
                UPDATE resolved_entities SET
                brief_summary = %s,
                market_sentiment = %s,
                recent_developments = %s,
                swot_analysis = %s,
                last_updated = CURRENT_TIMESTAMP
                WHERE entity_id = %s
            """, (
                report.get('executive_summary'),
                report.get('sentiment'),
                json.dumps(report.get('developments', [])),
                json.dumps(report.get('swot', {})),
                entity_id
            ))
            
    return report

@app.get("/history")
async def get_historical_data(canonical_name: str):
    """Step 4: 5-Year History (Web + AI)"""
    agent = QuinnAgent()
    return agent.fetch_historical_summary(canonical_name)

@app.post("/query")
async def semantic_query(prompt: str):
    """
    Legacy Analyst Query: Use Chat Intelligence internally
    """
    return await chat_intelligence(ChatRequest(message=prompt))

@app.get("/vector/records")
async def get_vector_records():
    """Fetch raw records from Milvus and flatten metadata"""
    from src.storage.vector_db import VectorDBManager
    vdb = VectorDBManager()
    vdb.connect()
    collection = vdb.create_collection()
    collection.load()
    results = collection.query(expr="id >= 0", output_fields=["entity_id", "corporate_name", "industry_sector", "metadata_json"], limit=50)
    
    # Flatten metadata for the frontend modal
    flattened = []
    for r in results:
        meta = json.loads(r.get('metadata_json', '{}')) if r.get('metadata_json') else {}
        # Merge metadata into the main record
        flattened.append({**r, **meta})
    return flattened

@app.delete("/db/delete/{entity_id}")
async def delete_db_record(entity_id: str):
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        cur.execute("DELETE FROM resolved_entities WHERE entity_id = %s", (entity_id,))
    return {"status": "success"}

@app.delete("/vector/delete/{entity_id}")
async def delete_vector_record(entity_id: str):
    from src.storage.vector_db import VectorDBManager
    vdb = VectorDBManager()
    vdb.connect()
    coll = vdb.create_collection()
    coll.delete(expr=f"entity_id == '{entity_id}'")
    return {"status": "success"}

@app.get("/reports/web-data")
async def get_web_data():
    """Retrieve external enrichment data stored in Iceberg/Postgres"""
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        # Use full data for modal visibility
        cur.execute("SELECT * FROM resolved_entities ORDER BY last_updated DESC")
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

@app.get("/parquet/records")
async def get_parquet_records():
    """Fetch raw records from processed Parquet files split by source"""
    from src.ingestion.data_version_manager import ParquetDataLoader
    loader = ParquetDataLoader()
    try:
        sc, fin = loader.load_all()
        return {
            "supply_chain": json.loads(sc.to_json(orient='records')),
            "financial": json.loads(fin.to_json(orient='records'))
        }
    except Exception as e:
        return {"error": str(e)}

@app.get("/mapping")
async def get_mapping():
    """View corporate name mappings/clusters"""
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        cur.execute("SELECT * FROM corporate_mapping ORDER BY entity_id")
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

@app.get("/status")
async def get_status():
    if not state.pipeline:
        return {"status": "IDLE", "steps": []}
    return {
        "status": state.pipeline.status,
        "steps": state.pipeline.steps
    }

@app.delete("/mapping/delete/{raw_name}")
async def delete_mapping(raw_name: str):
    """Delete a specific name-to-entity mapping"""
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        cur.execute("DELETE FROM corporate_mapping WHERE raw_name = %s", (raw_name,))
        return {"status": "deleted"}
def convert_numpy_types(obj):
    """Recursively convert numpy types to native Python types for JSON serialization"""
    if isinstance(obj, (np.integer, np.int8, np.int16, np.int32, np.int64)):
        return int(obj)
    elif isinstance(obj, (np.floating, np.float16, np.float32, np.float64)):
        return float(obj)
    elif isinstance(obj, np.ndarray):
        return obj.tolist()
    elif isinstance(obj, np.bool_):
        return bool(obj)
    elif isinstance(obj, dict):
        return {k: convert_numpy_types(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [convert_numpy_types(item) for item in obj]
    elif pd.isna(obj):
        return None
    elif isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    else:
        try:
            return str(obj)
        except:
            return None

@app.get("/truth/details")
async def get_truth_details(entity_id: str):
    """Deep cross-platform data fusion for the Truth Table - searches canonical + all aliases"""
    pg = PostgresManager()
    pg.connect()
    
    details = {
        "postgres": None,
        "vector": None,
        "mappings": [],
        "parquet_sc": [],
        "parquet_fin": [],
        "canonical_name": None,
        "all_aliases": []
    }
    
    with pg.conn.cursor() as cur:
        # 1. Postgres Master
        cur.execute("SELECT * FROM resolved_entities WHERE entity_id = %s", (entity_id,))
        if cur.rowcount > 0:
            details["postgres"] = dict(zip([d[0] for d in cur.description], cur.fetchone()))
            
        # 2. All aliases/mappings for this cluster
        cur.execute("SELECT * FROM corporate_mapping WHERE entity_id = %s", (entity_id,))
        cols = [d[0] for d in cur.description]
        details["mappings"] = [dict(zip(cols, row)) for row in cur.fetchall()]
        
    # 3. Vector Data
    from src.storage.vector_db import VectorDBManager
    vdb = VectorDBManager()
    vdb.connect()
    try:
        coll = vdb.create_collection()
        coll.load()
        res = coll.query(expr=f"entity_id == '{entity_id}'", output_fields=["*"], limit=1)
        if res:
            meta = json.loads(res[0].get('metadata_json', '{}')) if res[0].get('metadata_json') else {}
            details["vector"] = {**res[0], **meta}
    except Exception as e:
        print(f"Vector truth error: {e}")

    # 4. Parquet Raw Records - Search by canonical name AND all aliases
    from src.ingestion.data_version_manager import ParquetDataLoader
    loader = ParquetDataLoader()
    try:
        sc, fin = loader.load_all()
        
        # Get canonical name from multiple sources
        canonical_name = None
        if details["postgres"]:
            canonical_name = details["postgres"].get('corporate_name_canonical')
        
        # Check entity_master table
        if not canonical_name:
            with pg.conn.cursor() as cur:
                cur.execute("SELECT canonical_name FROM entity_master WHERE entity_id = %s", (entity_id,))
                row = cur.fetchone()
                if row:
                    canonical_name = row[0]
        
        # Get all aliases from mappings
        aliases = [m['raw_name'] for m in details["mappings"]]
        
        # Get aliases from master_links.json
        import os
        master_path = "data/master_links.json"
        if os.path.exists(master_path):
            try:
                with open(master_path, 'r') as f:
                    master_data = json.load(f)
                    entry = next((e for e in master_data if e['entity_id'] == entity_id), None)
                    if entry:
                        if not canonical_name:
                            canonical_name = entry.get('canonical_name')
                        # Add all aliases from master_links
                        for alias in entry.get('aliases', []):
                            if alias not in aliases:
                                aliases.append(alias)
            except:
                pass
        
        # Store for frontend
        details["canonical_name"] = canonical_name
        details["all_aliases"] = aliases
        
        # Build search list (lowercase for matching)
        search_names = set()
        if canonical_name:
            search_names.add(canonical_name.lower())
        for alias in aliases:
            search_names.add(alias.lower())
        search_list = list(search_names)
        
        def safe_serialize_df(df):
            """Safely convert DataFrame to list of dicts with native Python types"""
            if df.empty: 
                return []
            records = df.to_dict(orient='records')
            cleaned_records = [convert_numpy_types(record) for record in records]
            return cleaned_records

        # Supply Chain Match - Search by canonical name + all aliases
        if not sc.empty and search_list:
            # Find company name column
            col = next((c for c in ['corporate_name_s1', 'corporate_name', 'company_name'] if c in sc.columns), None)
            if col:
                # Search for canonical name OR any alias (case-insensitive)
                matches = sc[sc[col].str.lower().isin(search_list)]
                if not matches.empty:
                    details["parquet_sc"] = safe_serialize_df(matches)
                    print(f"✓ Found {len(matches)} Supply Chain records for {canonical_name} (searched {len(search_list)} names)")

        # Financial Match - Search by canonical name + all aliases
        if not fin.empty and search_list:
            # Find company name column
            col = next((c for c in ['corporate_name_s2', 'company_name', 'corporate_name'] if c in fin.columns), None)
            if col:
                # Search for canonical name OR any alias (case-insensitive)
                matches = fin[fin[col].str.lower().isin(search_list)]
                if not matches.empty:
                    details["parquet_fin"] = safe_serialize_df(matches)
                    print(f"✓ Found {len(matches)} Financial records for {canonical_name} (searched {len(search_list)} names)")
            
    except Exception as e:
        print(f"Parquet truth error: {e}")
        import traceback
        traceback.print_exc()

    # 5. Calculation Breakup (Aggregated across cluster)
    breakup = {
        "total_revenue": 0.0,
        "total_profit": 0.0,
        "record_counts": {
            "sc": len(details["parquet_sc"]),
            "fin": len(details["parquet_fin"])
        },
        "consolidated_suppliers": []
    }
    
    for f in details["parquet_fin"]:
        # Extract numeric values from strings like "60.5B"
        def parse_val(v):
            if not v or not isinstance(v, str): return 0.0
            v = v.upper().replace('$', '').replace(',', '').strip()
            mult = 1.0
            if 'B' in v: mult = 1e9; v = v.replace('B', '')
            elif 'M' in v: mult = 1e6; v = v.replace('M', '')
            try: return float(v) * mult
            except: return 0.0
        
        breakup["total_revenue"] += parse_val(f.get('annual_revenue'))
        breakup["total_profit"] += parse_val(f.get('net_profit'))

    all_suppliers = set()
    for s in details["parquet_sc"]:
        sups = s.get('top_suppliers', '')
        if sups:
            for item in sups.split(','):
                all_suppliers.add(item.strip())
    breakup["consolidated_suppliers"] = list(all_suppliers)
    
    details["calculation_breakup"] = breakup
    
    # Clean all numpy types from the entire response before returning
    cleaned_details = convert_numpy_types(details)
        
    return cleaned_details

# --- Step 3: Enrichment Endpoints ---

@app.get("/search/all")
async def search_all(query: str):
    """Search all resolved entities from master links"""
    import json
    import os
    master_path = "data/master_links.json"
    if not os.path.exists(master_path):
        return []
    
    try:
        if not os.path.exists(master_path):
            return []
        with open(master_path, 'r') as f:
            master_data = json.load(f)
            
        results = []
        for entry in master_data:
            if query.lower() in entry['canonical_name'].lower():
                results.append({
                    "entity_id": entry['entity_id'],
                    "canonical_name": entry['canonical_name'],
                    "aliases": entry.get('aliases', [])
                })
        return results[:10]
    except Exception as e:
        print(f"Universal search error: {e}")
        return []

@app.get("/enrich/list")
async def enriched_list():
    """List only enrichment entities (NOT historical records)"""
    try:
        vdb = VectorDBManager()
        vdb.connect()
        if not vdb.collection:
            vdb.create_collection()
        vdb.collection.load()
        # Fetch all but we filter in python for isolation if needed
        res = vdb.collection.query(expr="id >= 0", output_fields=["entity_id", "corporate_name", "industry_sector", "metadata_json"])
        
        output = []
        for r in res:
            try:
                meta = json.loads(r.get('metadata_json', '{}'))
                # Isolate records: Skip if is_historical is true
                if not meta.get('is_historical'):
                    output.append(r)
            except:
                output.append(r) # Include if parsing fails (fallback)
        return output
    except Exception as e:
        print(f"Enrich list error: {e}")
        return []

@app.post("/enrich/trigger")
@trace_function("enrichment_trigger")
async def enrich_trigger(req: EnrichTriggerRequest):
    """Run full web enrichment for a specific entity"""
    try:
        agent = EnrichmentAgent()
        vdb = VectorDBManager()
        vdb.connect()
        pg = PostgresManager()
        pg.connect()
        
        # 1. Fetch internal context from Postgres/Truth Table logic
        # For simplicity, we create a basic entity object for the agent
        entity_context = {
            "entity_id": req.entity_id,
            "corporate_name_canonical": req.canonical_name,
            "sc_data": {}, # Could be populated from DB
            "fin_data": {}
        }
        
        # 2. Run Agent
        enriched_data = agent.enrich_entity(entity_context)
        
        # 3. Store in Vector DB
        vdb.insert_entities([enriched_data])
        
        # 4. Store in Postgres resolved_entities table if it exists
        try:
            pg.register_alias(req.entity_id, req.canonical_name, enriched_data['corporate_name_canonical'], force_update=True)
            # Update additional fields in resolved_entities if needed
        except:
            pass
            
        return {"status": "success", "data": enriched_data}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return {"status": "error", "message": str(e)}

@app.post("/enrich/delete")
async def enrich_delete(req: EnrichTriggerRequest):
    """Delete ONLY enrichment data from vector DB (preserves history)"""
    try:
        vdb = VectorDBManager()
        vdb.connect()
        if not vdb.collection:
            vdb.create_collection()
        vdb.collection.load()
        # Find the specific enrichment record for this ID
        res = vdb.collection.query(expr=f"entity_id == '{req.entity_id}'", output_fields=["id", "metadata_json"])
        target_ids = []
        for r in res:
            meta = json.loads(r.get('metadata_json', '{}'))
            if not meta.get('is_historical'):
                target_ids.append(r['id'])
        
        if target_ids:
            # Delete by primary keys
            expr = f"id in [{','.join(map(str, target_ids))}]"
            vdb.collection.delete(expr)
            vdb.collection.flush()
            
        return {"status": "success", "message": f"Enrichment for {req.entity_id} removed, history preserved."}
    except Exception as e:
        return {"status": "error", "message": str(e)}

@app.get("/db/records")
async def get_db():
    pg = PostgresManager()
    pg.connect()
    with pg.conn.cursor() as cur:
        # Fetch full data to populate the detailed modal
        cur.execute("SELECT * FROM resolved_entities ORDER BY last_updated DESC LIMIT 100")
        columns = [desc[0] for desc in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]

@app.get("/files/stats")
async def get_stats():
    raw_dir = Path("data/raw")
    stats = []
    for csv in ["supply_chain.csv", "financial_data.csv"]:
        path = raw_dir / csv
        if path.exists():
            df = pd.read_csv(path)
            stats.append({
                "name": csv, 
                "rows": len(df), 
                "size": f"{path.stat().st_size / 1024:.1f} KB",
                "modified": datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
            })
        else:
            stats.append({"name": csv, "rows": 0, "size": "N/A", "modified": "N/A"})
    return stats

@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """Upload CSV file with UUID to prevent naming conflicts"""
    import uuid
    from pathlib import Path
    
    raw_dir = Path("data/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    
    # Add UUID to filename to prevent conflicts
    file_ext = Path(file.filename).suffix
    file_stem = Path(file.filename).stem
    unique_filename = f"{file_stem}_{uuid.uuid4().hex[:8]}{file_ext}"
    
    file_path = raw_dir / unique_filename
    with open(file_path, "wb") as buffer:
        buffer.write(await file.read())
    
    return {
        "filename": unique_filename,
        "original_filename": file.filename,
        "status": "uploaded"
    }

@app.websocket("/ws/progress")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    state.websockets.append(websocket)
    
    # Send current state immediately if something is running
    if state.pipeline:
        try:
            msg = json.dumps({
                "type": "progress",
                "steps": state.pipeline.steps,
                "current_idx": state.pipeline.current_step_index,
                "is_running": state.is_running
            })
            await websocket.send_text(msg)
        except:
            pass

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        state.websockets.remove(websocket)

app.mount("/", StaticFiles(directory="src/api/static", html=True), name="static")
