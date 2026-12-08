# Personal Finance Intelligence Platform

A privacy-first, API-driven personal finance platform that provides intelligent transaction analysis, financial health insights, and anomaly detection.

## 🎯 Features

- **Transaction Management**: Import, categorize, and analyze financial transactions
- **Intelligent Categorization**: Rule-based transaction categorization with ML-ready architecture
- **Financial Health Score**: Get insights into your financial well-being
- **RESTful API**: Clean, well-documented API with OpenAPI/Swagger
- **Privacy-First**: Your data stays yours - no third-party sharing

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Docker and Docker Compose
- PostgreSQL 15+ (or use Docker)

### Installation

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd my-perfect-project
   ```

2. **Set up environment variables**
   ```bash
   cp .env.example .env
   # Edit .env with your configuration
   ```

3. **Start services with Docker Compose**
   ```bash
   docker-compose up -d
   ```

4. **Install dependencies**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements-dev.txt  # includes runtime deps
   ```

5. **Run database migrations**
   ```bash
   alembic upgrade head
   ```

6. **Start the development server**
   ```bash
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

7. **Access the API**
   - API: http://localhost:8000
   - Swagger UI: http://localhost:8000/docs
   - ReDoc: http://localhost:8000/redoc

## 📁 Project Structure

```
my-perfect-project/
├── app/
│   ├── main.py              # FastAPI application entry point
│   ├── config.py            # Configuration management
│   ├── database.py          # Database connection
│   ├── models/              # SQLAlchemy models
│   ├── schemas/             # Pydantic schemas
│   ├── api/                 # API routes
│   ├── services/            # Business logic
│   ├── core/                # Core utilities (auth, security)
│   └── utils/               # Helper functions
├── alembic/                 # Database migrations
├── tests/                   # Test suite
├── docker/                  # Docker configuration
└── requirements.txt         # Dependencies
```

## 🧪 Testing

Run tests with coverage:
```bash
pytest --cov=app --cov-report=html
```

## 📚 API Documentation

Once the server is running, visit:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc

## 🔐 Authentication

The API uses JWT-based authentication. To use protected endpoints:

1. Register a user: `POST /api/v1/auth/register`
2. Login: `POST /api/v1/auth/login`
3. Use the access token in the `Authorization` header: `Bearer <token>`

## 🛠️ Development

### Code Quality

- **Linting**: `ruff check .`
- **Formatting**: `black .`
- **Type Checking**: `mypy app`

### Database Migrations

- Create migration: `alembic revision --autogenerate -m "description"`
- Apply migrations: `alembic upgrade head`
- Rollback: `alembic downgrade -1`

## 🤝 Contributing

This is a learning project. Contributions and suggestions are welcome!

## 📄 License

MIT License

## 🙏 Acknowledgments

Built with FastAPI, PostgreSQL, and modern Python async patterns.

