import uvicorn

if __name__ == "__main__":
    uvicorn.run("health_model.api:app", host="127.0.0.1", port=8000, reload=False)
