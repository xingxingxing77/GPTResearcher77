

def get_retriever(retriever: str):
    from ..tools.registry import retriever_class

    return retriever_class(retriever)


def get_retrievers(headers: dict[str, str], cfg):
    if headers.get("retrievers"):
        retrievers = headers.get("retrievers").split(",")
    elif headers.get("retriever"):
        retrievers = [headers.get("retriever")]
    elif cfg.retrievers:
        if isinstance(cfg.retrievers, str):
            retrievers = cfg.retrievers.split(",")
        else:
            retrievers = cfg.retrievers
    elif cfg.retriever:
        retrievers = [cfg.retriever]
    else:
        retrievers = [get_default_retriever().__name__]

    retrievers = [r.strip() for r in retrievers if r and r.strip()]

    retriever_classes = [get_retriever(r) or get_default_retriever() for r in retrievers]
    
    return retriever_classes


def get_default_retriever():
    from ..tools.registry import retriever_class

    return retriever_class("tavily")