FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./agent/requirements.txt
RUN pip install --no-cache-dir -r agent/requirements.txt
COPY . ./agent
# Run as a normal user, not root: if someone ever broke in, they could do much less.
RUN useradd --create-home --uid 10001 appuser
USER appuser
EXPOSE 8000
CMD ["uvicorn", "agent.app:app", "--host", "0.0.0.0", "--port", "8000"]
