"""Central configuration. Everything tunable lives here or in environment variables."""
import os
from pathlib import Path

# --- Silence CrewAI telemetry/trace prompts BEFORE crewai is imported anywhere ---
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_DISABLE_TRACKING", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_DISABLE_VERSION_CHECK", "true")

from dotenv import load_dotenv  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = Path(os.getenv("OLIST_DATA_DIR", PROJECT_ROOT / "data"))
DB_PATH = Path(os.getenv("OLIST_DB_PATH", DATA_DIR / "olist.db"))
HISTORY_DB_PATH = Path(os.getenv("OLIST_HISTORY_DB", DATA_DIR / "chat_history.db"))
FLOW_STATE_PATH = Path(os.getenv("OLIST_FLOW_STATE_DB", DATA_DIR / "flow_state.db"))
TRACE_PATH = Path(os.getenv("OLIST_TRACE_FILE", DATA_DIR / "trace.log"))
TRACE_ENABLED = os.getenv("OLIST_TRACE", "1") != "0"
RESULTS_DIR = PROJECT_ROOT / "evaluation" / "results"

# --- Model ---
MODEL = os.getenv("OLIST_MODEL", "gpt-4o-mini")
TEMPERATURE = 0.0
SEED = int(os.getenv("OLIST_SEED", "42"))
LLM_TIMEOUT_S = 60.0
# USD per 1M tokens (input, output). Edit if OpenAI changes prices.
PRICES = {
    "gpt-4o-mini": (0.15, 0.60),
    "gemini-3.5-flash-lite": (0.30, 2.50),   # paid-tier list price; the free tier is not billed
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
}

# --- Execution limits (enforced in code) ---
MAX_RETRIES = 3            # shared cap: SQL errors + validator rejections per question
QUERY_TIMEOUT_S = 10.0
MAX_ROWS = 1000
PREVIEW_ROWS = 20          # rows the run_sql tool shows the Analyst
EVIDENCE_ROWS = 50         # rows the Validator and Presenter see (all 27 states fit)
MAX_SQL_CALLS = 8          # hard cap on run_sql calls per question
HISTORY_TURNS = 6          # chat messages given to the LLM as context
MASK_SALT = "olist-insights-v1"

# --- Allowlisted business tables ---
ALLOWED_TABLES = [
    "orders", "order_items", "order_payments", "order_reviews",
    "products", "sellers", "customers", "geolocation",
    "product_category_name_translation",
]

# CSV file name -> table name
CSV_TO_TABLE = {
    "olist_orders_dataset.csv": "orders",
    "olist_order_items_dataset.csv": "order_items",
    "olist_order_payments_dataset.csv": "order_payments",
    "olist_order_reviews_dataset.csv": "order_reviews",
    "olist_products_dataset.csv": "products",
    "olist_sellers_dataset.csv": "sellers",
    "olist_customers_dataset.csv": "customers",
    "olist_geolocation_dataset.csv": "geolocation",
    "product_category_name_translation.csv": "product_category_name_translation",
}

# Expected columns per table (used by loader verification and the synthetic DB)
TABLE_COLUMNS = {
    "orders": ["order_id", "customer_id", "order_status", "order_purchase_timestamp",
               "order_approved_at", "order_delivered_carrier_date",
               "order_delivered_customer_date", "order_estimated_delivery_date"],
    "order_items": ["order_id", "order_item_id", "product_id", "seller_id",
                    "shipping_limit_date", "price", "freight_value"],
    "order_payments": ["order_id", "payment_sequential", "payment_type",
                       "payment_installments", "payment_value"],
    "order_reviews": ["review_id", "order_id", "review_score", "review_comment_title",
                      "review_comment_message", "review_creation_date",
                      "review_answer_timestamp"],
    "products": ["product_id", "product_category_name", "product_name_lenght",
                 "product_description_lenght", "product_photos_qty", "product_weight_g",
                 "product_length_cm", "product_height_cm", "product_width_cm"],
    "sellers": ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
    "customers": ["customer_id", "customer_unique_id", "customer_zip_code_prefix",
                  "customer_city", "customer_state"],
    "geolocation": ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng",
                    "geolocation_city", "geolocation_state"],
    "product_category_name_translation": ["product_category_name",
                                          "product_category_name_english"],
}

# --- Privacy policy (see guardrails.py) ---
MASKED_COLUMNS = {"customer_id", "customer_unique_id"}                # hashed in outputs
EXCLUDED_COLUMNS = {                                                    # never shown raw
    "customer_zip_code_prefix", "seller_zip_code_prefix", "geolocation_zip_code_prefix",
    "geolocation_lat", "geolocation_lng",
    "review_comment_title", "review_comment_message",
}
CUSTOMER_ID_COLUMNS = {"customer_id", "customer_unique_id"}
LOCATION_COLUMNS = {"customer_city", "customer_state", "geolocation_city", "geolocation_state"}


def api_key_name(model: str | None = None) -> str:
    """The environment variable that must hold the key for the chosen model."""
    return "GEMINI_API_KEY" if (model or MODEL).startswith("gemini/") else "OPENAI_API_KEY"
