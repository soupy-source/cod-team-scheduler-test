FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY tests ./tests
RUN python -c "import discord" && python -m unittest discover -s tests -v
CMD ["python", "-u", "bot.py"]
