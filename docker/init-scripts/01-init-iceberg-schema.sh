#!/bin/bash
# Iceberg catalog schema initialization script

set -e

echo "Initializing Iceberg catalog schema..."

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    -- Create Iceberg catalog tables if they don't exist
    CREATE TABLE IF NOT EXISTS iceberg_tables (
      catalog_name VARCHAR(255) NOT NULL,
      table_namespace VARCHAR(255) NOT NULL,
      table_name VARCHAR(255) NOT NULL,
      metadata_location TEXT,
      previous_metadata_location TEXT,
      PRIMARY KEY (catalog_name, table_namespace, table_name)
    );
    
    CREATE TABLE IF NOT EXISTS iceberg_namespace_properties (
      catalog_name VARCHAR(255) NOT NULL,
      namespace VARCHAR(255) NOT NULL,
      property_key VARCHAR(255),
      property_value TEXT,
      PRIMARY KEY (catalog_name, namespace, property_key)
    );
    
    -- Grant permissions
    GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO $POSTGRES_USER;
    
    -- Display created tables
    \dt
EOSQL

echo "Iceberg catalog schema initialized successfully!"
