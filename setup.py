from setuptools import setup, find_packages

setup(
    name="contexq",
    version="0.1.0",
    packages=find_packages(),
    install_requires=[
        "pandas",
        "pydantic",
        "pydantic-settings",
        "pyarrow",
        "sqlalchemy",
        "psycopg2-binary",
        "pymilvus",
        "pyiceberg",
        "tavily-python",
        "ollama",
    ],
)
