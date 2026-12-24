"""Scoring rubric. Edit here, not in scoring.py. Reader profile: LLM/GPU infrastructure, MLOps,
platform engineering; based near Zurich; pays himself."""

PROFILE = ("Senior Linux/infrastructure engineer moving into LLM infrastructure, GPU/HPC and MLOps "
           "platform engineering. Runs an on-prem AI platform (Kubernetes, GitOps, Ollama/vLLM, RAG, "
           "LiteLLM gateway) on Tesla GPUs. Wants engineering depth and contacts on the Swiss market, "
           "not management or strategy talks. Pays for events himself.")

# keyword prefix -> points. Matched at a word start, case-insensitive ("agent" hits "agentic").
# Hyphens in the event text are turned into spaces first, so write "open source", "on prem".
TOPIC_CORE = 18
TOPIC_GOOD = 10
TOPIC_NEG = -15
TOPIC_CAP = 50

CORE = ["gpu", "hpc", "mlops", "llmops", "kubernetes", "cloud native", "inference",
        "model serving", "vllm", "on prem", "infrastructure", "infrastruktur", "platform engineering",
        "devops", "red hat", "openshift", "linux", "scientific computing", "data cent", "rechenzentr",
        "observability", "opentelemetry", "hardware", "slurm", "cuda", "sre", "pytorch", "de identif", "anonymi", "pseudonymi"]
GOOD = ["llm", "rag", "agent", "open source", "transformer", "fine tun", "sovereign", "simulat",
        "generative ai", "machine learning", "deep learning", "developer", "engineering",
        "hackathon", "cloud", "security", "large models", "production", "evaluat", "mcp"]
NEG = ["marketing", "hr", "human resources", "legal", "recht", "leadership", "führung", "fuehrung",
       "board member", "verwaltungsrat", "executive", "ceo", "cxo", "investor", "sales", "social work",
       "soziale arbeit", "hochschullehre", "teaching", "prompting", "non programmer", "sme", "kmu",
       "public administration", "verwaltung", "decision makers", "invitation", "dinner", "lunch",
       "product management", "produktmanagement", "epidemiolog", "government", "regulat", "policy"]

COST_FREE, COST_LOW, COST_MID, COST_UNKNOWN = 20, 15, 8, 8
PRICE_LOW = 100      # CHF, up to here cost is not a factor
PRICE_CEILING = 400  # CHF, above this the verdict is SKIP
MID_BAND_MIN_TOPIC = 20   # CHF 100-400 needs at least this topic score
MIN_TOPIC = 10            # below this the verdict is SKIP whatever else scores

ZH = ["zürich", "zurich", "zuerich", "dübendorf", "duebendorf", "winterthur", "wädenswil", "rüschlikon",
      "kloten", "schlieren", "dietikon", "uster", "oerlikon", "stettbach", "wallisellen", "opfikon"]
NEAR = ["zug", "baden", "rapperswil", "aarau", "luzern", "lucerne", "pfäffikon", "brugg", "schaffhausen"]
LOC_ZH, LOC_NEAR, LOC_ONLINE, LOC_FAR = 15, 10, 6, 0
FAR_MIN_TOPIC = 40        # travel only for strong technical conferences, and never more than MAYBE

FORMAT = {"conference": 10, "meetup": 8, "workshop": 8, "networking": 6, "webinar": 2}
FORMAT_DEFAULT = 5

GO_AT, MAYBE_AT = 60, 42
GO_MIN_TOPIC = 40          # GO needs a core keyword or at least this topic score
MAYBE_MIN_TOPIC = 20       # one generic keyword is not enough for MAYBE


# ---- public profile: technical relevance only. No price ceiling, no distance, no personal overrides.
PUBLIC_GO_AT = 36          # topic + format, and at least one core keyword
PUBLIC_MAYBE_MIN_TOPIC = 20

# ---- categories for grouping. Order matters only for ties (first wins).
CATEGORIES = [
    ("Observability & Reliability", "#Observability", ["observability", "opentelemetry", "sre"]),
    ("AI Security & Data Privacy", "#AISecurity", ["de identif", "anonymi", "pseudonymi", "security"]),
    ("AI Infrastructure & Hardware", "#AIInfrastructure",
     ["gpu", "hpc", "hardware", "inference", "model serving", "vllm", "on prem", "data cent", "rechenzentr",
      "slurm", "cuda", "scientific computing", "infrastructure", "infrastruktur", "sovereign"]),
    ("Cloud Native & Platform Engineering", "#CloudNative",
     ["kubernetes", "cloud native", "platform engineering", "devops", "red hat", "openshift", "linux", "cloud"]),
    ("MLOps & LLM Engineering", "#MLOps",
     ["mlops", "llmops", "llm", "rag", "pytorch", "transformer", "fine tun", "machine learning",
      "deep learning", "large models", "evaluat", "generative ai", "production"]),
    ("AI Agents & Developer Tooling", "#AIAgents",
     ["agent", "developer", "engineering", "hackathon", "mcp", "open source", "simulat"]),
]
DEFAULT_CATEGORY = ("Other AI Events", "#AI")

# University calendars list seminars from every discipline, and many mention "machine learning"
# or "engineering" in passing. Events from these sources need a core keyword to be listed at all.
STRICT_SOURCES = {"epfl-memento"}
