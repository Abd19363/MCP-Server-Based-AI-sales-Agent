# Use official Python image
FROM python:3.11-slim

# Set work directory
WORKDIR /app

# Copy only the necessary files
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the entire project
COPY . .

# Expose MCP server port (default 8001)
EXPOSE 10000

# Environment variables (can be overridden at runtime)
ENV MCP_HOST=0.0.0.0
ENV MCP_PORT=8001

# Command to run the server
CMD ["python", "server.py"]
