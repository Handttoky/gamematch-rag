"""A developer's real .env must never make provider-mocked tests paid tests."""
import os

os.environ['PYTHON_DOTENV_DISABLED']='1'
