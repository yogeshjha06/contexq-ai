import logging
import json
import re
from typing import Dict, Optional, List, Any
from langchain_groq import ChatGroq
from langchain.agents import AgentExecutor, create_react_agent
from langchain.tools import Tool
from langchain_core.prompts import PromptTemplate
from src.config.settings import settings
from src.otel import trace_function

logger = logging.getLogger(__name__)


class EntityResolutionAgent:
    """
    Quinn AI - Multi-Agent Strategic Analyst
    Agents: Web Search, Truth Table Fetcher, Chart Generator
    """
    def __init__(self):
        self.llm = ChatGroq(
            api_key=settings.groq_api_key,
            model_name=settings.groq_model,
            temperature=0.1,
            max_retries=2,
            timeout=60
        )
        
        # Define tools
        self.tools = [
            Tool(
                name="search_web",
                func=self.search_web,
                description="Search the web for real-time information about companies, news, or market data. Input should be a search query string."
            ),
            Tool(
                name="fetch_company_data",
                func=self._fetch_company_wrapper,
                description="Fetch internal company data from Truth Table database including financial records, supply chain data, and SWOT analysis. Input should be a company name."
            )
        ]
        
        # Create agent with proper ReAct prompt
        prompt = PromptTemplate.from_template(
            """Answer the following question as best you can. You have access to the following tools:

{tools}

Use the following format:

Question: the input question you must answer
Thought: you should always think about what to do
Action: the action to take, should be one of [{tool_names}]
Action Input: the input to the action
Observation: the result of the action
... (this Thought/Action/Action Input/Observation can repeat N times)
Thought: I now know the final answer
Final Answer: the final answer to the original input question

IMPORTANT: If you already have enough information from previous observations, provide the Final Answer immediately without additional actions.

Conversation History:
{chat_history}

Begin!

Question: {input}
Thought:{agent_scratchpad}"""
        )
        
        self.agent = create_react_agent(self.llm, self.tools, prompt)
        self.agent_executor = AgentExecutor(
            agent=self.agent, 
            tools=self.tools, 
            verbose=True, 
            handle_parsing_errors=True,
            max_iterations=3,
            max_execution_time=30
        )
    
    def _fetch_company_wrapper(self, company_name: str) -> str:
        """Wrapper to return string for LangChain tool"""
        data = self.fetch_truth_table_data(company_name)
        if "error" in data:
            return f"Error: {data['error']}"
        return json.dumps(data, indent=2)

    def _clean_json(self, content: str) -> str:
        content = content.strip()
        content = re.sub(r'[\x00-\x1F\x7F]', '', content)
        if "{" in content and "}" in content:
            content = content[content.find("{"):content.rfind("}")+1]
        return content

    # AGENT 1: Web Search Agent
    @trace_function("web_search")
    def search_web(self, query: str) -> str:
        """Tavily search for real-time intelligence."""
        import requests
        try:
            url = "https://api.tavily.com/search"
            payload = {
                "query": query,
                "search_depth": "advanced",
                "max_results": 5,
                "include_raw_content": False
            }
            headers = {"Authorization": f"Bearer {settings.tavily_api_key}"}
            response = requests.post(url, json=payload, headers=headers, timeout=15)
            if response.status_code == 200:
                results = response.json().get('results', [])
                context = []
                for r in results:
                    snippet = r['content'][:400] + "..." if len(r['content']) > 400 else r['content']
                    context.append(f"**{r['title']}** ({r['url']})\n{snippet}")
                return "\n\n".join(context)
        except Exception as e:
            logger.error(f"Web search failed: {e}")
            return ""
        return ""

    # AGENT 2: Truth Table Data Fetcher
    @trace_function("fetch_truth_table")
    def fetch_truth_table_data(self, company_query: str) -> Dict:
        """Fetch unified company data from Truth Table API"""
        import requests
        try:
            # Search for company
            search_res = requests.get(f"http://localhost:8000/search/all?query={company_query}", timeout=30)
            if search_res.status_code != 200:
                return {"error": "Company not found"}
            
            companies = search_res.json()
            if not companies:
                return {"error": "No matching company found"}
            
            # Get first match
            entity_id = companies[0]['entity_id']
            canonical_name = companies[0]['canonical_name']
            
            # Fetch full truth table data with longer timeout
            truth_res = requests.get(f"http://localhost:8000/truth/details?entity_id={entity_id}", timeout=60)
            if truth_res.status_code != 200:
                return {"error": "Failed to fetch company data"}
            
            data = truth_res.json()
            return {
                "entity_id": entity_id,
                "canonical_name": canonical_name,
                "aliases": data.get('all_aliases', []),
                "supply_chain": data.get('parquet_sc', []),
                "financial": data.get('parquet_fin', []),
                "enrichment": data.get('vector', {}),
                "postgres": data.get('postgres', {})
            }
        except Exception as e:
            logger.error(f"Truth table fetch failed: {e}")
            return {"error": str(e)}

    # AGENT 3: Chart Generator
    def generate_chart(self, chart_context: str, data: Dict) -> Dict:
        """Generate Chart.js compatible JSON from data"""
        system_msg = """You are a Data Visualization Specialist. 
        Create a Chart.js compatible JSON based on the data provided.
        
        Return ONLY JSON:
        {
            "type": "bar" or "pie" or "line",
            "label": "Metric Name",
            "labels": ["Label1", "Label2"],
            "data": [10.5, 20.0]
        }
        """
        try:
            res = self.llm.invoke([
                ("system", system_msg), 
                ("user", f"Context: {chart_context}\nData: {json.dumps(data)}")
            ])
            return json.loads(self._clean_json(res.content))
        except:
            return None

    # MAIN AGENT: Quinn Strategic Chat
    def strategic_chat(self, message: str, history: List[Dict]) -> Dict:
        """Quinn's main intelligence interface with LangChain agent"""
        logger.info(f"🧠 Quinn processing: {message}")
        
        # Handle simple greetings without agent
        greetings = ['hi', 'hello', 'hey', 'greetings']
        if message.lower().strip() in greetings:
            return {
                "answer": "Hi! I'm Quinn, an AI assistant built by the ContexQ team. I'm here to help you with next-generation data intelligence solutions. I can search the web for real-time information and fetch company data from our Truth Table database. How can I assist you today?",
                "needs_chart": False
            }
        
        # Build history context
        history_str = "\n".join([f"User: {h.get('user', '')}\nQuinn: {h.get('quinn', '')}" for h in history[-5:]])
        
        try:
            # Run agent
            result = self.agent_executor.invoke({
                "input": message,
                "chat_history": history_str
            })
            
            answer = result.get('output', 'No response generated')
            
            # Sanitize markdown
            answer = re.sub(r'\*\*([^*]+)\*\*', r'\1', answer)
            answer = re.sub(r'\*([^*]+)\*', r'\1', answer)
            answer = re.sub(r'#{1,6}\s+', '', answer)
            answer = re.sub(r'^[-*+]\s+', '', answer, flags=re.MULTILINE)
            
            return {
                "answer": answer,
                "needs_chart": False
            }
        except Exception as e:
            logger.error(f"Agent execution failed: {e}")
            return {
                "answer": "I encountered an error. Please try again.",
                "needs_chart": False
            }

    # Entity Resolution for Step 2 pipeline
    def resolve_cluster(self, candidates: List[Dict]) -> Dict:
        """Entity Resolution for Step 2 pipeline"""
        logger.info(f"🧠 Layer 2 AI: Resolving cluster with {len(candidates)} candidates")
        prompt = PromptTemplate.from_template(
            """You are an expert Entity Resolution Agent. 
            Review this cluster and determine the canonical company name.
            
            Records: {list}
            
            Return JSON:
            {{
                "match": true/false,
                "canonical_name": "Official Company Name",
                "confidence_score": 0.0-1.0,
                "reasoning": "Brief explanation"
            }}
            """
        )
        try:
            res = self.llm.invoke(prompt.format(list=json.dumps(candidates)))
            return json.loads(self._clean_json(res.content))
        except Exception as e:
            logger.error(f"Resolution error: {e}")
            return {"match": False, "canonical_name": None, "confidence_score": 0.0, "reasoning": str(e)}

    # Web Scraping for Step 3 enrichment
    def scrape_for_enrichment(self, canonical_name: str) -> dict:
        """Web scraping for Step 3 enrichment endpoint"""
        try:
            web_data = self.search_web(f"{canonical_name} company overview financial performance")
            return {
                "web_results": web_data,
                "answer": web_data[:500] if web_data else ""
            }
        except Exception as e:
            logger.error(f"Scrape error: {e}")
            return {"web_results": "", "answer": ""}

QuinnAgent = EntityResolutionAgent
