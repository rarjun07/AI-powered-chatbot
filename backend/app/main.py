from fastapi import FastAPI

app = FastAPI(
    title="AI-powered Chatbot API",
    description="Backend API for the AI-powered chatbot internship project.",
    version="0.1.0",
)


@app.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Report that the API process is responding."""
    return {"status": "ok"}
