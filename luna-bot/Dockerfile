FROM python:3.11-slim

# Node.js (for the Claude CLI) + minimal runtime deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @anthropic-ai/claude-code \
    && npm cache clean --force

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py claude_runner.py sessions.py voice.py ./
COPY CLAUDE.md .

CMD ["python", "-u", "bot.py"]
