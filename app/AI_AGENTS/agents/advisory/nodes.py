"""
Advisory Agent Nodes
====================
Node functions for the RAG-based advisory workflow.

This implements hybrid retrieval:
1. Graph queries for structured knowledge
2. Vector search for detailed documents
3. Reranking for relevance
4. LLM generation with retrieved context
"""

from typing import Dict, Any, List
import json

from langchain_core.messages import HumanMessage, AIMessage

from app.AI_AGENTS.agents.advisory.state import AdvisoryState
from app.AI_AGENTS.core.embeddings import voyage_embeddings
from app.AI_AGENTS.core.vector_store import vector_store
from app.AI_AGENTS.graph_db.client import neo4j_client
from app.AI_AGENTS.core.llm import get_analysis_llm
from app.config.config import get_settings

settings = get_settings()
llm = get_analysis_llm()


async def analyze_query(state: AdvisoryState) -> Dict[str, Any]:
    """
    Determine if query needs retrieval.
    
    Simple queries can be answered directly;
    complex questions need RAG.
    """
    query = state['query']
    
    # Keywords that indicate retrieval is needed
    retrieval_keywords = [
        'how', 'what', 'when', 'why', 'should', 'best', 'optimal',
        'recommend', 'advice', 'help', 'problem', 'issue', 'disease',
        'pest', 'fertiliz', 'irrigat', 'harvest', 'plant', 'ndvi',
        'ndre', 'ndwi', 'index', 'stress', 'deficien', 'threshold'
    ]
    
    needs_retrieval = any(kw in query.lower() for kw in retrieval_keywords)
    
    # Short conversational messages don't need retrieval
    if len(query.split()) < 4 and not needs_retrieval:
        needs_retrieval = False
    else:
        needs_retrieval = True
    
    return {"needs_retrieval": needs_retrieval}


async def retrieve_from_graph(state: AdvisoryState) -> Dict[str, Any]:
    """
    Retrieve structured knowledge from Neo4j.
    
    Queries different node types based on query content:
    - Thresholds for crop/stage questions
    - Stress conditions for problem questions
    - Interventions for treatment questions
    - Index definitions for index questions
    """
    if not state.get('needs_retrieval', True):
        return {"graph_results": None}
    
    query = state['query']
    field_context = state.get('field_context', {})
    
    graph_results = {}
    
    crop = field_context.get('crop_id') or field_context.get('crop') if field_context else None
    stage = field_context.get('growth_stage_id') or field_context.get('growth_stage') if field_context else None
    
    # Get threshold information
    if crop and stage:
        threshold_query = """
        MATCH (t:ThresholdProfile)
        WHERE t.crop_id CONTAINS $crop AND t.growth_stage_id CONTAINS $stage
        RETURN t.thresholds as thresholds, t.expected_trajectory as trajectory
        LIMIT 1
        """
        try:
            thresholds = await neo4j_client.execute_query(threshold_query, {
                "crop": crop,
                "stage": stage
            })
            if thresholds:
                graph_results['thresholds'] = json.loads(thresholds[0].get('thresholds', '{}'))
        except Exception:
            pass
    
    # Search for stress conditions
    if any(kw in query.lower() for kw in ['stress', 'problem', 'issue', 'disease', 'deficien', 'yellow', 'wilt']):
        stress_query = """
        MATCH (s:StressCondition)
        WHERE toLower(s.name) CONTAINS toLower($search)
           OR toLower(s.description) CONTAINS toLower($search)
        RETURN s.id as id, s.name as name, s.description as description, s.category as category
        LIMIT 5
        """
        try:
            stresses = await neo4j_client.execute_query(stress_query, {"search": query[:50]})
            if stresses:
                graph_results['stress_conditions'] = stresses
        except Exception:
            pass
    
    # Get interventions
    if any(kw in query.lower() for kw in ['treat', 'fix', 'solve', 'apply', 'spray', 'irrigat', 'fertiliz']):
        intervention_query = """
        MATCH (p:InterventionProtocol)
        WHERE toLower(p.name) CONTAINS toLower($search)
           OR toLower(p.type) CONTAINS toLower($search)
        RETURN p.name as name, p.type as type, p.rate as rate, 
               p.timing as timing, p.application_method as method
        LIMIT 5
        """
        try:
            interventions = await neo4j_client.execute_query(intervention_query, {"search": query[:30]})
            if interventions:
                graph_results['interventions'] = interventions
        except Exception:
            pass
    
    # Get vegetation index information
    index_keywords = ['ndvi', 'ndre', 'ndwi', 'evi', 'savi', 'lai', 'gndvi', 'msavi', 'arvi', 'cig', 'cire', 'ndmi', 'index']
    if any(idx in query.lower() for idx in index_keywords):
        index_query = """
        MATCH (i:VegetationIndex)
        WHERE toLower(i.name) CONTAINS toLower($search)
           OR toLower(i.id) CONTAINS toLower($search)
        RETURN i.name as name, i.full_name as full_name, 
               i.high_indicates as high_indicates,
               i.low_indicates as low_indicates,
               i.best_for_crops as best_crops,
               i.sensitive_to as sensitive_to
        LIMIT 3
        """
        try:
            indices = await neo4j_client.execute_query(index_query, {"search": query})
            if indices:
                graph_results['index_info'] = indices
        except Exception:
            pass
    
    return {"graph_results": graph_results if graph_results else None}


async def retrieve_from_vector(state: AdvisoryState) -> Dict[str, Any]:
    """
    Retrieve semantic knowledge from vector store.
    
    Uses Voyage AI for embedding and reranking.
    """
    if not state.get('needs_retrieval', True):
        return {"vector_results": None}
    
    query = state['query']
    field_context = state.get('field_context', {})
    
    try:
        # Embed query with context
        if field_context:
            query_embedding = await voyage_embeddings.embed_with_field_context(
                query=query,
                crop=field_context.get('crop'),
                growth_stage=field_context.get('growth_stage'),
                region=field_context.get('region')
            )
        else:
            query_embedding = await voyage_embeddings.embed_query(query)
        
        # Search vector store
        crop_filter = field_context.get('crop') if field_context else None
        
        results = await vector_store.search(
            query_embedding=query_embedding,
            top_k=8,
            crop_filter=crop_filter
        )
        
        # Rerank results
        if len(results) > 4:
            documents = [r['text'] for r in results]
            rerank_results = voyage_embeddings.rerank(query, documents, top_k=4)
            
            reranked = []
            for item in rerank_results:
                result = results[item['index']]
                result['rerank_score'] = item['relevance_score']
                reranked.append(result)
            
            results = reranked
        
        return {"vector_results": results}
        
    except Exception as e:
        print(f"Vector retrieval error: {e}")
        return {"vector_results": None}


async def combine_context(state: AdvisoryState) -> Dict[str, Any]:
    """
    Combine graph and vector results into context string.
    
    Formats retrieved knowledge for the LLM prompt.
    """
    graph_results = state.get('graph_results', {})
    vector_results = state.get('vector_results', [])
    
    sections = []
    sources = []
    
    # Format graph results
    if graph_results:
        sections.append("## Structured Knowledge\n")
        
        if 'thresholds' in graph_results:
            sections.append("### Optimal Index Ranges")
            for idx, thresh in list(graph_results['thresholds'].items())[:5]:
                opt_min = thresh.get('optimal_min', 'N/A')
                opt_max = thresh.get('optimal_max', 'N/A')
                sections.append(f"- **{idx.upper()}**: {opt_min} - {opt_max}")
                interp = thresh.get('interpretation_notes', '')
                if interp:
                    sections.append(f"  - {interp[:100]}")
            sources.append("Knowledge Graph - Thresholds")
        
        if 'stress_conditions' in graph_results:
            sections.append("\n### Related Conditions")
            for stress in graph_results['stress_conditions']:
                sections.append(f"- **{stress['name']}** ({stress['category']})")
                desc = stress.get('description', '')[:150]
                sections.append(f"  {desc}...")
            sources.append("Knowledge Graph - Stress Conditions")
        
        if 'interventions' in graph_results:
            sections.append("\n### Available Interventions")
            for intervention in graph_results['interventions']:
                sections.append(f"- **{intervention['name']}** ({intervention['type']})")
                sections.append(f"  - Rate: {intervention.get('rate', 'See guidelines')}")
                sections.append(f"  - Timing: {intervention.get('timing', 'As needed')}")
            sources.append("Knowledge Graph - Interventions")
        
        if 'index_info' in graph_results:
            sections.append("\n### Vegetation Index Information")
            for idx in graph_results['index_info']:
                sections.append(f"- **{idx['name']}** ({idx.get('full_name', '')})")
                high_ind = idx.get('high_indicates', [])
                low_ind = idx.get('low_indicates', [])
                if high_ind:
                    sections.append(f"  - High values indicate: {', '.join(high_ind[:3])}")
                if low_ind:
                    sections.append(f"  - Low values indicate: {', '.join(low_ind[:3])}")
            sources.append("Knowledge Graph - Index Definitions")
    
    # Format vector results
    if vector_results:
        sections.append("\n## Detailed Knowledge\n")
        for i, result in enumerate(vector_results[:4], 1):
            source = result.get('metadata', {}).get('source', 'Knowledge Base')
            sections.append(f"### Source {i}: {source}")
            sections.append(result['text'][:600])
            sections.append("")
            sources.append(source)
    
    combined = "\n".join(sections) if sections else "No specific knowledge found for this query."
    
    return {
        "combined_context": combined,
        "sources_used": list(set(sources))
    }


async def generate_response(state: AdvisoryState) -> Dict[str, Any]:
    """
    Generate response using retrieved context.
    
    Uses Claude to synthesize retrieved knowledge into a helpful answer.
    """
    messages = state['messages']
    query = state['query']
    combined_context = state.get('combined_context', '')
    field_context = state.get('field_context', {})
    sources = state.get('sources_used', [])
    
    # Build system prompt
    system_prompt = f"""You are an expert agricultural advisor AI with deep knowledge of precision agriculture, vegetation indices, and crop management.

Your knowledge comes from:
1. A specialized agricultural knowledge graph with crop-specific thresholds and stress signatures
2. Detailed agricultural documents and best practices

## Retrieved Knowledge:
{combined_context}

## Current Context:
{f"Crop: {field_context.get('crop', 'Not specified')}" if field_context else "No specific field context provided."}
{f"Growth Stage: {field_context.get('growth_stage', 'Not specified')}" if field_context else ""}
{f"Region: {field_context.get('region', 'Not specified')}" if field_context else ""}

## Guidelines:
1. Answer based on the retrieved knowledge when relevant
2. Be specific - use actual values and thresholds when available
3. If the knowledge doesn't cover the question, say so and provide general guidance
4. Use farmer-friendly language
5. Be concise but complete
6. If recommending actions, include timing and rates when known
7. Do not make up specific numbers if not in the context"""

    # Build messages for LLM
    llm_messages = [{"role": "system", "content": system_prompt}]
    
    for msg in messages:
        role = "user" if isinstance(msg, HumanMessage) else "assistant"
        llm_messages.append({"role": role, "content": msg.content})
    
    response = await llm.ainvoke(llm_messages)
    
    return {
        "response": response.content,
        "messages": [AIMessage(content=response.content)]
    }


async def handle_simple_response(state: AdvisoryState) -> Dict[str, Any]:
    """
    Handle queries that don't need retrieval.
    
    For simple conversational messages.
    """
    messages = state['messages']
    
    llm_messages = [
        {"role": "system", "content": "You are a friendly agricultural advisor. Keep responses brief and helpful."}
    ]
    
    for msg in messages:
        role = "user" if isinstance(msg, HumanMessage) else "assistant"
        llm_messages.append({"role": role, "content": msg.content})
    
    response = await llm.ainvoke(llm_messages)
    
    return {
        "response": response.content,
        "messages": [AIMessage(content=response.content)],
        "sources_used": []
    }
