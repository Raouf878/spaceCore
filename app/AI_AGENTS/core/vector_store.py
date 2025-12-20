"""
Vector Store Module
===================
Supabase pgvector store for agricultural knowledge retrieval.
"""

import os
from typing import List, Dict, Any, Optional
from supabase import create_client, Client


class VectorStore:
    """
    Vector store wrapper using Supabase pgvector.
    
    Stores and retrieves agricultural knowledge embeddings.
    """
    
    def __init__(self):
        self.url = os.getenv("SUPABASE_URL")
        self.key = os.getenv("SUPABASE_KEY")
        self.table_name = os.getenv("VECTOR_TABLE", "knowledge_embeddings")
        
        if self.url and self.key:
            self.client: Client = create_client(self.url, self.key)
        else:
            self.client = None
            print("Warning: Supabase credentials not set. Vector store unavailable.")
    
    async def search(
        self,
        query_embedding: List[float],
        top_k: int = 8,
        crop_filter: Optional[str] = None,
        similarity_threshold: float = 0.5
    ) -> List[Dict[str, Any]]:
        """
        Search for similar documents using cosine similarity.
        
        Args:
            query_embedding: The query embedding vector
            top_k: Number of results to return
            crop_filter: Optional filter by crop type
            similarity_threshold: Minimum similarity score
            
        Returns:
            List of matching documents with metadata
        """
        if not self.client:
            return []
        
        try:
            # Use Supabase RPC for vector similarity search
            params = {
                "query_embedding": query_embedding,
                "match_count": top_k,
                "match_threshold": similarity_threshold
            }
            
            if crop_filter:
                params["filter_crop"] = crop_filter
            
            # Call the similarity search function
            result = self.client.rpc(
                "match_knowledge_embeddings",
                params
            ).execute()
            
            if result.data:
                return [
                    {
                        "id": row.get("id"),
                        "text": row.get("content"),
                        "metadata": row.get("metadata", {}),
                        "similarity": row.get("similarity", 0),
                        "source": row.get("source", "knowledge_base")
                    }
                    for row in result.data
                ]
            
            return []
            
        except Exception as e:
            print(f"Vector search error: {e}")
            return []
    
    async def add_documents(
        self,
        texts: List[str],
        embeddings: List[List[float]],
        metadatas: Optional[List[Dict[str, Any]]] = None
    ) -> List[str]:
        """
        Add documents with embeddings to the store.
        
        Args:
            texts: List of document texts
            embeddings: List of embedding vectors
            metadatas: Optional list of metadata dicts
            
        Returns:
            List of inserted document IDs
        """
        if not self.client:
            return []
        
        if metadatas is None:
            metadatas = [{} for _ in texts]
        
        try:
            records = [
                {
                    "content": text,
                    "embedding": embedding,
                    "metadata": metadata
                }
                for text, embedding, metadata in zip(texts, embeddings, metadatas)
            ]
            
            result = self.client.table(self.table_name).insert(records).execute()
            
            return [row["id"] for row in result.data] if result.data else []
            
        except Exception as e:
            print(f"Error adding documents: {e}")
            return []
    
    async def delete_documents(self, ids: List[str]) -> bool:
        """
        Delete documents by ID.
        
        Args:
            ids: List of document IDs to delete
            
        Returns:
            True if successful
        """
        if not self.client:
            return False
        
        try:
            self.client.table(self.table_name).delete().in_("id", ids).execute()
            return True
        except Exception as e:
            print(f"Error deleting documents: {e}")
            return False


# Create singleton instance
vector_store = VectorStore()
