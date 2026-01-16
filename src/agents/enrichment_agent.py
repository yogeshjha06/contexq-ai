import json
import requests
import logging
import time
import re
from typing import Dict, List, Optional, Tuple
from datetime import datetime

from ..config.settings import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EnrichmentAgent:
    """Agent for enriching entities with external market intelligence"""
    
    def __init__(self):
        self.tavily_api_key = settings.tavily_api_key
        self.tavily_url = "https://api.tavily.com/search"
        from langchain_groq import ChatGroq
        self.llm = ChatGroq(
            api_key=settings.groq_api_key,
            model_name=settings.groq_model,
            temperature=0.1
        )
        
    def search_comprehensive(self, corporate_name: str) -> Tuple[str, List[str]]:
        """Fetch deep raw context for LLM analysis and return URLs"""
        queries = [
            f"{corporate_name} official website and company overview",
            f"{corporate_name} latest news developments scandals 2024 2025",
            f"{corporate_name} industry sector and annual revenue",
            f"{corporate_name} SWOT analysis strengths weaknesses opportunities threats"
        ]
        
        all_context = []
        all_urls = []
        for q in queries:
            try:
                response = requests.post(self.tavily_url, json={
                    "query": q, "search_depth": "advanced", "max_results": 3
                }, headers={"Authorization": f"Bearer {self.tavily_api_key}"}, timeout=20)
                if response.status_code == 200:
                    for r in response.json().get('results', []):
                        all_context.append(f"Source: {r['url']}\nContent: {r['content']}")
                        if r['url'] not in all_urls:
                            all_urls.append(r['url'])
            except: continue
        return "\n\n---\n\n".join(all_context), all_urls[:5]

    def enrich_entity(self, entity: Dict) -> Dict:
        """
        Deep enrichment using Groq Reasoning + Tavily Context
        Addresses SWOT, Industry, Revenue, and Developments.
        """
        name = entity.get('corporate_name_canonical', '')
        logger.info(f"🚀 DEEP ENRICHMENT STARTED: {name}")
        
        # 1. Gather raw web context
        context, raw_urls = self.search_comprehensive(name)
        trimmed_context = context[:8000] if context else "No recent web data found."
        
        industry_ctx = entity.get('industry_sector', 'Unknown')
        sc_json = json.dumps(entity.get('sc_data', {}))
        fin_json = json.dumps(entity.get('fin_data', {}))

        # 2. Reasoning with Groq
        prompt = f"""
        You are a Lead Data Intelligence Analyst. 
        Synthesize internal records and web context for '{name}' (Industry: {industry_ctx}).

        INTERNAL SUPPLY CHAIN DATA:
        {sc_json}

        INTERNAL FINANCIAL DATA:
        {fin_json}

        EXTERNAL WEB CONTEXT:
        {trimmed_context}

        HINTED SOURCES:
        {raw_urls}

        INSTRUCTIONS:
        1. Set 'corporate_name_canonical' to the globally recognized BRAND name.
        2. Create a 'brief_summary' (Intelligence Report) - synthesize internal + web data.
        3. Extract SWOT analysis (Strengths, Weaknesses, Opportunities, Threats) as lists.
        4. Extract 'intelligence_sources' using the HINTED SOURCES above or from the context.
        5. Return ONLY a valid JSON object. 
        6. DO NOT include any comments (// or /* */) or annotations inside the JSON.
        7. Ensure numeric fields are pure numbers, not strings with suffixes.

        RETURN JSON STRUCTURE (STRICTLY NO COMMENTS):
        {{
            "corporate_name_canonical": "Standard Brand Name",
            "industry_sector": "Specific Sector",
            "annual_revenue": 0.0,
            "market_sentiment": "positive/negative/neutral",
            "adverse_media_score": 0.0,
            "brief_summary": "4-5 sentence Executive Intelligence Report.",
            "recent_developments": ["List major news items"],
            "swot_analysis": {{
                "strengths": ["Item1", "Item2"],
                "weaknesses": ["Item1", "Item2"],
                "opportunities": ["Item1", "Item2"],
                "threats": ["Item1", "Item2"]
            }},
            "activity_regions": "Global/Regional scope",
            "agent_confidence_score": 0.95,
            "llm_signature": "{settings.groq_model}",
            "intelligence_sources": ["URL1", "URL2"]
        }}
        """
        
        # Initialize defaults to prevent blank UI
        entity.update({
            "market_sentiment": "neutral",
            "adverse_media_score": 0.0,
            "annual_revenue": 0.0,
            "brief_summary": "Enrichment failed or partial.",
            "swot_analysis": {"strengths": [], "weaknesses": [], "opportunities": [], "threats": []},
            "intelligence_sources": raw_urls,
            "recent_developments": [],
            "llm_signature": f"{settings.groq_model} (edition: Groq Cloud)"
        })

        # 2. Reasoning with Groq (with Retry Logic)
        retries = 3
        delay = 44
        content = ""
        
        try:
            for attempt in range(retries):
                try:
                    logger.info(f"🧠 Synthesizing 360-degree Intelligence for {name} (Attempt {attempt+1}/{retries})...")
                    response = self.llm.invoke(prompt)
                    content = response.content.strip()
                    logger.info(f"📡 Raw LLM Response (first 500 chars): {content[:500]}")
                    
                    # Robust JSON extraction and cleaning
                    match = re.search(r'(\{.*\})', content, re.DOTALL)
                    if not match:
                        raise ValueError("No JSON object found in LLM response.")
                    
                    clean_content = match.group(1)
                    
                    try:
                        # Use strict=False to allow literal control characters (like newlines) inside strings
                        enrich_data = json.loads(clean_content, strict=False)
                    except json.JSONDecodeError as je:
                        logger.warning(f"⚠️ Primary JSON parse failed: {je}. Attempting aggressive cleanup...")
                        
                        # 1. Remove comments safely (avoiding URLs with http:// or https://)
                        # We look for // that is NOT preceded by : (simple heuristic for URLs)
                        clean_content = re.sub(r'(?<!:)\/\/.*', '', clean_content)
                        
                        # 2. Fix trailing commas in objects and arrays
                        clean_content = re.sub(r',\s*\}', '}', clean_content)
                        clean_content = re.sub(r',\s*\]', ']', clean_content)
                        
                        # 3. Handle a common LLM error: missing comma between keys
                        # e.g., "key": "val" "next_key": "next_val" -> "key": "val", "next_key"
                        clean_content = re.sub(r'("\s*:\s*[^"]*")\s*(")', r'\1, \2', clean_content)
                        
                        try:
                            enrich_data = json.loads(clean_content, strict=False)
                        except Exception as e2:
                             logger.error(f"❌ Secondary cleanup failed: {e2}")
                             raise e2
                    
                    # Ensure mandatory numeric fields
                    for num_field in ['annual_revenue', 'adverse_media_score', 'agent_confidence_score']:
                        if num_field in enrich_data and not isinstance(enrich_data[num_field], (int, float)):
                            try:
                                val_str = str(enrich_data[num_field]).upper()
                                mult = 1.0
                                if 'B' in val_str: mult = 1e9
                                elif 'M' in val_str: mult = 1e6
                                nums = re.findall(r"[-+]?\d*\.\d+|\d+", val_str)
                                if nums:
                                    enrich_data[num_field] = float(nums[0]) * mult
                                else:
                                    enrich_data[num_field] = 0.0
                            except: enrich_data[num_field] = 0.0

                    # Merge with existing entity data
                    entity.update(enrich_data)
                    entity['enrichment_timestamp'] = datetime.now().isoformat()
                    logger.info(f"✅ Intelligence successfully synthesized for {name}")
                    return entity

                except Exception as e:
                    logger.warning(f"⚠️ Synthesis attempt {attempt+1} failed for {name}: {e}")
                    if attempt < retries - 1:
                        logger.info(f"⏳ Waiting {delay}s before retry...")
                        time.sleep(delay)
                    else:
                        logger.error(f"❌ All {retries} synthesis attempts failed for {name}.")
                        entity['resolution_reasoning'] = f"Synthesis failure after {retries} attempts: {str(e)}"
                        return entity
        finally:
            # Clean internal data used for context before returning
            entity.pop('sc_data', None)
            entity.pop('fin_data', None)
    
    def _process_search_results(self, result: Dict, search_type: str) -> Dict:
        """Process Tavily search results"""
        
        articles = []
        for item in result.get('results', []):
            articles.append({
                "title": item.get('title', ''),
                "url": item.get('url', ''),
                "snippet": item.get('content', ''),
                "score": item.get('score', 0.0),
            })
        
        if search_type == "adverse_media":
            # Calculate adverse media score (0-1, higher = more adverse)
            # Simple heuristic: number of results and their scores
            adverse_score = min(len(articles) * 0.2, 1.0)
            
            return {
                "adverse_media_score": adverse_score,
                "articles": articles,
            }
        
        elif search_type == "market_sentiment":
            # Determine sentiment (simplified)
            if len(articles) == 0:
                sentiment = "neutral"
                score = 0.5
            else:
                # In production, use NLP sentiment analysis
                avg_score = sum(a.get('score', 0) for a in articles) / len(articles)
                if avg_score > 0.7:
                    sentiment = "positive"
                    score = 0.7
                elif avg_score < 0.3:
                    sentiment = "negative"
                    score = 0.3
                else:
                    sentiment = "neutral"
                    score = 0.5
            
            return {
                "market_sentiment": sentiment,
                "sentiment_score": score,
                "articles": articles,
            }
        
        return {"articles": articles}

