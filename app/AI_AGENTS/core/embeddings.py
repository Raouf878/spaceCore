"""
Embeddings Module
=================
Voyage AI embeddings for agricultural knowledge retrieval.
"""

import os
from typing import List, Dict, Any, Optional

# Try to import voyageai, fallback to mock if not available
try:
    import voyageai
    VOYAGE_AVAILABLE = True
except ImportError:
    VOYAGE_AVAILABLE = False
    print("Warning: voyageai not installed. Using mock embeddings.")


class VoyageEmbeddings:
    """
    Voyage AI embeddings wrapper for agricultural domain.
    
    Supports:
    - Query embedding with optional field context
    - Document embedding
    - Reranking results
    """
    
    def __init__(self):
        self.api_key = os.getenv("VOYAGE_API_KEY")
        self.model = os.getenv("VOYAGE_EMBED_MODEL", "voyage-3")
        self.rerank_model = os.getenv("VOYAGE_RERANK_MODEL", "rerank-2")
        
        if VOYAGE_AVAILABLE and self.api_key:
            self.client = voyageai.AsyncClient(api_key=self.api_key)
            self.sync_client = voyageai.Client(api_key=self.api_key)
        else:
            self.client = None
            self.sync_client = None
    
    async def embed_query(self, query: str) -> List[float]:
        """
        Embed a query string.
        
        Args:
            query: The search query
            
        Returns:
            List of floats representing the embedding vector
        """
        if not self.client:
            # Return mock embedding for testing
            return [0.0] * 1024
        
        result = await self.client.embed(
            texts=[query],
            model=self.model,
            input_type="query"
        )
        return result.embeddings[0]
    
    async def embed_with_field_context(
        self,
        query: str,
        crop: Optional[str] = None,
        growth_stage: Optional[str] = None,
        region: Optional[str] = None
    ) -> List[float]:
        """
        Embed query with agricultural field context prepended.
        
        This helps the embedding capture domain-specific context
        for more relevant retrieval.
        
        Args:
            query: The search query
            crop: Optional crop type (e.g., 'wheat', 'corn')
            growth_stage: Optional growth stage (e.g., 'vegetative', 'flowering')
            region: Optional geographic region
            
        Returns:
            List of floats representing the embedding vector
        """
        # Build context prefix
        context_parts = []
        if crop:
            context_parts.append(f"Crop: {crop}")
        if growth_stage:
            context_parts.append(f"Growth stage: {growth_stage}")
        if region:
            context_parts.append(f"Region: {region}")
        
        if context_parts:
            context_prefix = " | ".join(context_parts)
            enhanced_query = f"[{context_prefix}] {query}"
        else:
            enhanced_query = query
        
        return await self.embed_query(enhanced_query)
    
    async def embed_documents(self, documents: List[str]) -> List[List[float]]:
        """
        Embed multiple documents.
        
        Args:
            documents: List of document texts
            
        Returns:
            List of embedding vectors
        """
        if not self.client:
            # Return mock embeddings for testing
            return [[0.0] * 1024 for _ in documents]
        
        result = await self.client.embed(
            texts=documents,
            model=self.model,
            input_type="document"
        )
        return result.embeddings
    
    def rerank(
        self,
        query: str,
        documents: List[str],
        top_k: int = 4
    ) -> List[Dict[str, Any]]:
        """
        Rerank documents by relevance to query.
        
        Args:
            query: The search query
            documents: List of document texts to rerank
            top_k: Number of top results to return
            
        Returns:
            List of dicts with 'index' and 'relevance_score' keys
        """
        if not self.sync_client:
            # Return mock reranking (just return top_k by original order)
            return [
                {"index": i, "relevance_score": 1.0 - (i * 0.1)}
                for i in range(min(top_k, len(documents)))
            ]
        
        result = self.sync_client.rerank(
            query=query,
            documents=documents,
            model=self.rerank_model,
            top_k=top_k
        )
        
        return [
            {"index": r.index, "relevance_score": r.relevance_score}
            for r in result.results
        ]
    
    async def arerank(
        self,
        query: str,
        documents: List[str],
        top_k: int = 4
    ) -> List[Dict[str, Any]]:
        """
        Async rerank documents by relevance to query.
        
        Args:
            query: The search query
            documents: List of document texts to rerank
            top_k: Number of top results to return
            
        Returns:
            List of dicts with 'index' and 'relevance_score' keys
        """
        if not self.client:
            # Return mock reranking
            return [
                {"index": i, "relevance_score": 1.0 - (i * 0.1)}
                for i in range(min(top_k, len(documents)))
            ]
        
        result = await self.client.rerank(
            query=query,
            documents=documents,
            model=self.rerank_model,
            top_k=top_k
        )
        
        return [
            {"index": r.index, "relevance_score": r.relevance_score}
            for r in result.results
        ]


# Create singleton instance
voyage_embeddings = VoyageEmbeddings()
