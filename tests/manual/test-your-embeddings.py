from gpt_researcher.config.config import Config
from gpt_researcher.memory.embedding_providers import Memory
import asyncio
import os
from dotenv import load_dotenv
load_dotenv()

async def main():
    cfg = Config()
    
    print("Current embedding configuration:")
    print(f"EMBEDDING env var: {os.getenv('EMBEDDING', 'Not set')}")
    print(f"EMBEDDING_PROVIDER env var: {os.getenv('EMBEDDING_PROVIDER', 'Not set')}")
    
    try:
        # 检查嵌入相关属性是否已设置
        print(f"cfg.embedding: {getattr(cfg, 'embedding', 'Not set')}")
        print(f"cfg.embedding_provider: {getattr(cfg, 'embedding_provider', 'Not set')}")
        print(f"cfg.embedding_model: {getattr(cfg, 'embedding_model', 'Not set')}")
        
        # 若未设置 embedding_provider 与 embedding_model，则使用默认值
        if not hasattr(cfg, 'embedding_provider') or not cfg.embedding_provider:
            print("Setting default embedding provider: openai")
            cfg.embedding_provider = "openai"
            
        if not hasattr(cfg, 'embedding_model') or not cfg.embedding_model:
            print("Setting default embedding model: text-embedding-3-small")
            cfg.embedding_model = "text-embedding-3-small"
        
        # 使用该配置创建 Memory 实例
        # 注意：不传 embedding_kwargs，因为它尚未被正确初始化
        memory = Memory(
            embedding_provider=cfg.embedding_provider,
            model=cfg.embedding_model
        )
        
        # 获取嵌入对象
        embeddings = memory.get_embeddings()
        
        # 用一段简单文本测试嵌入
        test_text = "This is a test sentence to verify embeddings are working correctly."
        embedding_vector = embeddings.embed_query(test_text)
        
        # 打印嵌入相关信息
        print(f"\nSuccess! Generated embeddings using provider: {cfg.embedding_provider}")
        print(f"Model: {cfg.embedding_model}")
        print(f"Embedding vector length: {len(embedding_vector)}")
        print(f"First few values: {embedding_vector[:5]}")
        
    except Exception as e:
        print(f"Error testing embeddings: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(main())