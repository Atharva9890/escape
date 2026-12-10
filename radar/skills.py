"""Skill taxonomy + extraction.

Every skill has a canonical display name and a list of regex aliases. A job's
"key skills" are the taxonomy skills its description mentions, ordered by how
often they appear. A resume's skills are found the same way, so scoring is a
plain, explainable set overlap.

Add or edit entries freely. Aliases are case-insensitive regexes wrapped in
word boundaries automatically; prefix an alias with "=" to make it
case-sensitive.
"""
from __future__ import annotations

import re
from functools import lru_cache

TAXONOMY: dict[str, list[str]] = {
    # Languages
    "Python": [r"python"],
    "SQL": [r"sql", r"t-sql", r"pl/sql"],
    "Java": [r"java(?!script)"],
    "Scala": [r"scala"],
    "JavaScript": [r"javascript", r"=JS"],
    "TypeScript": [r"typescript"],
    "Go": [r"golang", r"go \(golang\)", r"=Go(?=,|/|\)| and | or )"],
    "Rust": [r"=Rust"],
    "C++": [r"c\+\+"],
    "R": [r"r programming", r"r/python", r"python/r", r"r, python", r"python, r", r"r or python", r"python or r", r"r studio", r"rstudio"],
    "Bash": [r"bash", r"shell scripting"],
    # ML / DS
    "Machine Learning": [r"machine learning", r"=ML", r"ml models?", r"ml systems?", r"ml engineering"],
    "Deep Learning": [r"deep learning", r"neural networks?"],
    "NLP": [r"=NLP", r"natural language processing"],
    "Computer Vision": [r"computer vision", r"image recognition", r"object detection"],
    "Statistics": [r"statistics", r"statistical (?:modeling|analysis|methods|inference)"],
    "A/B Testing": [r"a/b test(?:s|ing)?", r"experimentation", r"causal inference"],
    "Time Series": [r"time[- ]series", r"forecasting"],
    "Recommender Systems": [r"recommend(?:er|ation) systems?", r"recsys", r"personalization"],
    "Feature Engineering": [r"feature engineering", r"feature stores?"],
    "PyTorch": [r"pytorch"],
    "TensorFlow": [r"tensorflow", r"keras"],
    "scikit-learn": [r"scikit[- ]learn", r"sklearn"],
    "XGBoost": [r"xgboost", r"lightgbm", r"catboost", r"gradient boost(?:ing|ed)"],
    "Pandas": [r"pandas"],
    "NumPy": [r"numpy"],
    "Jupyter": [r"jupyter"],
    "Hugging Face": [r"hugging ?face", r"transformers library"],
    "MLOps": [r"mlops", r"model deployment", r"model serving", r"ml infrastructure", r"ml pipelines?"],
    "MLflow": [r"mlflow"],
    "Kubeflow": [r"kubeflow"],
    "SageMaker": [r"sagemaker"],
    "Vertex AI": [r"vertex ai"],
    "AI/ML Algorithms": [r"ml algorithms", r"machine learning algorithms", r"ai/ml algorithms"],
    # GenAI
    "LLM": [r"=LLMs?", r"=LLMOps", r"large language models?", r"foundation models?"],
    "Generative AI": [r"generative ai", r"gen ?ai"],
    "RAG": [r"=RAG", r"retrieval[- ]augmented(?: generation)?"],
    "Prompt Engineering": [r"prompt engineering", r"prompt design", r"prompting"],
    "Fine-tuning": [r"fine[- ]tun(?:e|ing|ed)", r"=LoRA", r"rlhf", r"peft"],
    "AI Agents": [r"ai agents?", r"agentic", r"autonomous agents?", r"tool use", r"function calling"],
    "Multi-agent Orchestration": [r"multi[- ]agent"],
    "LangChain": [r"langchain"],
    "LangGraph": [r"langgraph"],
    "LlamaIndex": [r"llama ?index"],
    "FAISS": [r"faiss"],
    "Vector Databases": [r"vector (?:databases?|stores?|search|db)", r"pinecone", r"weaviate", r"pgvector", r"chroma(?:db)?", r"milvus", r"qdrant", r"faiss"],
    "Embeddings": [r"embeddings?"],
    "Evaluation Frameworks": [r"evals?", r"ragas", r"evaluation frameworks?", r"llm evaluation", r"model evaluation"],
    "OpenAI API": [r"openai api", r"gpt-4o?", r"openai"],
    "Anthropic Claude": [r"claude", r"anthropic api"],
    "AWS Bedrock": [r"bedrock"],
    # Data engineering
    "Spark": [r"=Spark", r"apache spark"],
    "PySpark": [r"pyspark"],
    "Airflow": [r"airflow"],
    "dbt": [r"dbt"],
    "Kafka": [r"kafka", r"confluent"],
    "Flink": [r"flink"],
    "ETL/ELT": [r"=ETL", r"=ELT", r"data pipelines?"],
    "Data Modeling": [r"data model(?:l)?ing", r"dimensional model(?:l)?ing", r"star schema"],
    "Data Warehousing": [r"data warehous(?:e|ing)", r"lakehouse", r"data lakes?"],
    "Snowflake": [r"snowflake"],
    "Databricks": [r"databricks"],
    "BigQuery": [r"bigquery"],
    "Redshift": [r"redshift"],
    "PostgreSQL": [r"postgres(?:ql)?"],
    "MySQL": [r"mysql"],
    "MongoDB": [r"mongo(?:db)?"],
    "Redis": [r"redis"],
    "DynamoDB": [r"dynamo ?db"],
    "Cassandra": [r"cassandra", r"scylla"],
    "Elasticsearch": [r"elasticsearch", r"opensearch"],
    "Hadoop": [r"hadoop", r"=Hive"],
    "Data Quality": [r"data quality", r"great expectations", r"data observability"],
    # Cloud / infra
    "AWS": [r"=AWS", r"amazon web services"],
    "AWS Lambda": [r"lambda functions?", r"aws lambda", r"=Lambda"],
    "GCP": [r"=GCP", r"google cloud"],
    "Azure": [r"azure"],
    "Cloud Platforms": [r"cloud platforms?", r"cloud infrastructure", r"cloud[- ]native"],
    "Docker": [r"docker", r"containers?"],
    "Kubernetes": [r"kubernetes", r"k8s", r"=EKS", r"=GKE"],
    "Terraform": [r"terraform", r"infrastructure as code"],
    "CI/CD": [r"ci/cd", r"continuous integration", r"github actions", r"jenkins"],
    "Linux": [r"linux", r"unix"],
    "Git": [r"=Git", r"version control"],
    # Software engineering
    "System Design": [r"system design", r"scalable systems?", r"architecture design"],
    "Distributed Systems": [r"distributed systems?", r"distributed computing", r"consensus", r"=Raft", r"paxos", r"fault[- ]toleran(?:t|ce)", r"high[- ]availability"],
    "APIs": [r"rest(?:ful)? apis?", r"apis?", r"graphql"],
    "gRPC": [r"grpc", r"protobuf", r"protocol buffers"],
    "Spring Boot": [r"spring boot", r"spring framework", r"=Spring"],
    "Event-driven Architecture": [r"event[- ]driven", r"event sourcing", r"=CQRS", r"saga pattern", r"pub/sub", r"message queues?", r"rabbitmq", r"=SQS", r"kinesis"],
    "Streaming": [r"stream processing", r"real[- ]time (?:data|streaming|pipelines?)", r"streaming (?:data|systems?|pipelines?)"],
    "Observability": [r"observability", r"prometheus", r"grafana", r"jaeger", r"opentelemetry", r"datadog", r"distributed tracing", r"=SLOs?"],
    "Helm": [r"helm"],
    "SRE": [r"=SRE", r"site reliability", r"on[- ]call", r"incident response"],
    "Payments": [r"payments?", r"fintech", r"financial services", r"ledger"],
    "Concurrency": [r"concurren(?:cy|t)", r"multi[- ]thread(?:ed|ing)"],
    "Performance Optimization": [r"latency", r"performance (?:tuning|optimization)", r"low[- ]latency", r"high[- ]throughput"],
    "Microservices": [r"microservices?"],
    "FastAPI": [r"fastapi"],
    "Flask": [r"flask"],
    "Django": [r"django"],
    "React": [r"=React", r"react\.?js"],
    "Node.js": [r"node\.?js"],
    "Testing": [r"unit test(?:s|ing)?", r"pytest", r"test[- ]driven", r"integration tests?"],
    "Debugging": [r"debugging", r"troubleshooting"],
    "Production AI": [r"production ai", r"production ml", r"ml in production", r"production[- ]grade (?:ai|ml)"],
    "Cybersecurity": [r"cybersecurity", r"security engineering", r"threat detection"],
    # Analytics / BI
    "Tableau": [r"tableau"],
    "Power BI": [r"power ?bi"],
    "Looker": [r"looker"],
    "Excel": [r"=Excel"],
    "Data Visualization": [r"data visuali[sz]ation", r"dashboards?"],
    "Product Analytics": [r"product analytics", r"metrics design", r"kpis?"],
    # Soft / delivery
    "Stakeholder Management": [r"stakeholders?", r"cross[- ]functional"],
    "Customer-facing": [r"customer[- ]facing", r"client[- ]facing", r"forward[- ]deployed"],
}

# Skills so generic they would inflate every score; excluded from job key-skills.
GENERIC = {"Git", "Debugging", "Excel", "Stakeholder Management", "Linux"}


def _wrap(alias: str) -> str:
    return rf"(?<![A-Za-z0-9+#]){alias}(?![A-Za-z0-9+#])"


@lru_cache(maxsize=None)
def _compiled() -> list[tuple[str, re.Pattern]]:
    """Aliases starting with '=' are case-sensitive (RAG, ETL, Spark, React...)
    so ordinary English words don't count as skills."""
    out = []
    for name, aliases in TAXONOMY.items():
        parts = [f"(?-i:{_wrap(a[1:])})" if a.startswith("=") else _wrap(a) for a in aliases]
        out.append((name, re.compile("|".join(parts), re.IGNORECASE)))
    return out


def extract_skills(text: str, include_generic: bool = True) -> dict[str, int]:
    """Return {skill: mention_count} for every taxonomy skill in text."""
    found: dict[str, int] = {}
    if not text:
        return found
    for name, pat in _compiled():
        n = len(pat.findall(text))
        if n:
            found[name] = n
    # Specific beats generic: PySpark implies Spark, AWS Lambda implies AWS, etc.
    if "PySpark" in found:
        found["Spark"] = found.get("Spark", 0) + found["PySpark"]
    if "AWS Lambda" in found or "AWS Bedrock" in found or "SageMaker" in found:
        found.setdefault("AWS", 1)
    if found.keys() & {"RAG", "LangChain", "LangGraph", "Prompt Engineering", "Fine-tuning"}:
        found.setdefault("LLM", 1)
    if "LangGraph" in found:
        found.setdefault("AI Agents", 1)
    if "FAISS" in found:
        found.setdefault("Vector Databases", 1)
    if "Multi-agent Orchestration" in found:
        found.setdefault("AI Agents", 1)
    if not include_generic:
        for g in GENERIC:
            found.pop(g, None)
    return found


def key_skills(description: str, title: str = "", limit: int = 15) -> list[str]:
    """The job's key skills: most-mentioned first, title mentions boosted."""
    counts = extract_skills(description, include_generic=False)
    for s in extract_skills(title, include_generic=False):
        counts[s] = counts.get(s, 0) + 3
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:limit]]
