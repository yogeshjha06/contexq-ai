"""
Data Version Manager
Handles CSV to Parquet conversion with versioning and change detection
"""

import pandas as pd
import hashlib
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional, Tuple
import logging

from ..config.settings import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class DataVersionManager:
    """
    Manages data versioning for CSV sources
    
    Features:
    - Converts CSV to Parquet
    - Detects changes via content hashing
    - Maintains version history
    - Provides latest version for pipeline
    """
    
    def __init__(self, data_dir: str = None):
        self.data_dir = Path(data_dir or settings.data_dir)
        self.raw_dir = self.data_dir / "raw"
        self.processed_dir = self.data_dir / "processed"
        self.versions_file = self.data_dir / "versions.json"
        
        # Ensure directories exist
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        
        # Load version history
        self.versions = self._load_versions()
    
    def _load_versions(self) -> Dict:
        """Load version metadata from JSON file"""
        if self.versions_file.exists():
            with open(self.versions_file, 'r') as f:
                return json.load(f)
        return {}
    
    def _save_versions(self):
        """Save version metadata to JSON file"""
        with open(self.versions_file, 'w') as f:
            json.dump(self.versions, f, indent=2)
    
    def _compute_hash(self, df: pd.DataFrame) -> str:
        """Compute hash of dataframe content for change detection"""
        # Convert dataframe to string representation and hash
        content = df.to_csv(index=False)
        return hashlib.sha256(content.encode()).hexdigest()
    
    def _get_version_number(self, source_name: str) -> int:
        """Get next version number for a source"""
        if source_name not in self.versions:
            return 1
        return len(self.versions[source_name]) + 1
    
    def process_csv_to_parquet(
        self, 
        csv_filename: str, 
        source_name: str
    ) -> Tuple[Path, bool]:
        """
        Process CSV to Parquet with versioning
        
        Args:
            csv_filename: Name of CSV file in raw directory
            source_name: Identifier for this data source (e.g., 'supply_chain', 'financial')
        
        Returns:
            Tuple of (parquet_path, is_new_version)
        """
        logger.info(f"{'='*70}")
        logger.info(f"📦 Processing: {csv_filename}")
        logger.info(f"{'='*70}")
        
        # Read CSV
        csv_path = self.raw_dir / csv_filename
        if not csv_path.exists():
            # Fallback to data root if not in raw folder
            csv_path = self.data_dir / csv_filename
            if not csv_path.exists():
                logger.warning(f"⚠️ CSV file not found: {csv_filename}. Skipping version creation.")
                return None, False
        
        logger.info(f"📄 Reading CSV: {csv_path}")
        df = pd.read_csv(csv_path)
        
        # Compute content hash
        current_hash = self._compute_hash(df)
        logger.info(f"🔐 Content hash: {current_hash[:16]}...")
        
        # Check if data changed
        is_new_version = True
        if source_name in self.versions and len(self.versions[source_name]) > 0:
            latest_version = self.versions[source_name][-1]
            if latest_version['content_hash'] == current_hash:
                logger.info(f"✅ No changes detected - using existing version {latest_version['version']}")
                is_new_version = False
                return Path(latest_version['parquet_path']), False
        
        # Data changed or first time - create new version
        version_num = self._get_version_number(source_name)
        timestamp = datetime.now().isoformat()
        
        # Create versioned parquet filename
        parquet_filename = f"{source_name}_v{version_num:03d}.parquet"
        parquet_path = self.processed_dir / parquet_filename
        
        logger.info(f"💾 Creating new version: v{version_num}")
        logger.info(f"📊 Records: {len(df)}")
        logger.info(f"📁 Output: {parquet_path}")
        
        # Inject Static Entity IDs if missing
        name_col = 'corporate_name_s1' if source_name == 'supply_chain' else 'corporate_name_s2'
        if 'static_entity_id' not in df.columns:
            logger.info(f"🆔 Generating static IDs for {source_name}")
            def gen_id(name):
                h = hashlib.sha256(str(name).strip().upper().encode()).hexdigest()
                return f"ENT{h[:8].upper()}"
            df['static_entity_id'] = df[name_col].apply(gen_id)

        # Convert to Parquet
        df.to_parquet(parquet_path, engine='pyarrow', compression='snappy')
        
        # Update version metadata
        version_metadata = {
            'version': version_num,
            'timestamp': timestamp,
            'content_hash': current_hash,
            'parquet_path': str(parquet_path),
            'csv_source': str(csv_path),
            'record_count': len(df),
            'columns': list(df.columns),
            'file_size_bytes': parquet_path.stat().st_size
        }
        
        if source_name not in self.versions:
            self.versions[source_name] = []
        
        self.versions[source_name].append(version_metadata)
        self._save_versions()
        
        # Calculate size reduction
        csv_size = csv_path.stat().st_size
        parquet_size = parquet_path.stat().st_size
        reduction = ((csv_size - parquet_size) / csv_size) * 100
        
        logger.info(f"✅ Version created successfully")
        logger.info(f"📉 Size: {csv_size} bytes (CSV) → {parquet_size} bytes (Parquet)")
        logger.info(f"🎯 Compression: {reduction:.1f}% reduction")
        
        return parquet_path, True
    
    def get_latest_version(self, source_name: str) -> Optional[Dict]:
        """Get metadata for latest version of a source"""
        if source_name not in self.versions or len(self.versions[source_name]) == 0:
            return None
        return self.versions[source_name][-1]
    
    def load_latest_data(self, source_name: str) -> pd.DataFrame:
        """Load the latest version of data as DataFrame and ensure static IDs exist"""
        latest = self.get_latest_version(source_name)
        if not latest:
            logger.warning(f"No versions found for source: {source_name}. Returning empty DataFrame.")
            return pd.DataFrame()
        
        parquet_path_str = latest['parquet_path'].replace('\\', '/')
        parquet_path = Path(parquet_path_str)
        logger.info(f"📖 Loading {source_name} v{latest['version']} ({latest['record_count']} records)")
        
        df = pd.read_parquet(parquet_path)
        
        # Ensure static_entity_id exists even in old versions
        if 'static_entity_id' not in df.columns:
            name_col = 'corporate_name_s1' if source_name == 'supply_chain' else 'corporate_name_s2'
            if name_col in df.columns:
                def gen_id(name):
                    h = hashlib.sha256(str(name).strip().upper().encode()).hexdigest()
                    return f"ENT{h[:8].upper()}"
                df['static_entity_id'] = df[name_col].apply(gen_id)
        
        return df
    
    def get_version_history(self, source_name: str = None) -> Dict:
        """Get full version history, optionally filtered by source"""
        if source_name:
            return {source_name: self.versions.get(source_name, [])}
        return self.versions

    def delete_version(self, source_name: str, version_num: int) -> bool:
        """Delete a specific version's file and metadata"""
        if source_name not in self.versions:
            return False
        
        # Find version by number
        version_idx = -1
        target_path = None
        for i, v in enumerate(self.versions[source_name]):
            if v['version'] == version_num:
                version_idx = i
                target_path = Path(v['parquet_path'])
                break
        
        if version_idx == -1:
            return False
            
        # Delete file if exists
        try:
            if target_path and target_path.exists():
                target_path.unlink()
                logger.info(f"Deleted file: {target_path}")
        except Exception as e:
            logger.error(f"Failed to delete file {target_path}: {e}")
            
        # Remove metadata
        self.versions[source_name].pop(version_idx)
        self._save_versions()
        logger.info(f"Deleted metadata for {source_name} v{version_num}")
        return True
    
    def print_version_summary(self):
        """Print summary of all versions"""
        logger.info(f"\n{'='*70}")
        logger.info(f"📚 DATA VERSION SUMMARY")
        logger.info(f"{'='*70}")
        
        if not self.versions:
            logger.info("No versions tracked yet.")
            return
        
        for source_name, versions in self.versions.items():
            logger.info(f"\n📦 {source_name.upper()}")
            logger.info(f"   Total Versions: {len(versions)}")
            
            if versions:
                latest = versions[-1]
                logger.info(f"   Latest Version: v{latest['version']}")
                logger.info(f"   Last Updated: {latest['timestamp']}")
                logger.info(f"   Records: {latest['record_count']}")
                logger.info(f"   File: {Path(latest['parquet_path']).name}")
        
        logger.info(f"\n{'='*70}")


class ParquetDataLoader:
    """
    Updated data loader that uses Parquet with versioning
    Replaces CSVLoader with version-aware Parquet loading
    """
    
    def __init__(self, data_dir: str = None):
        self.version_manager = DataVersionManager(data_dir)
        self.data_dir = Path(data_dir or settings.data_dir)
    
    def initialize_from_csv(
        self, 
        supply_chain_csv: str = "supply_chain.csv",
        financial_csv: str = "financial_data.csv"
    ):
        """
        Initialize pipeline by converting CSVs to versioned Parquet
        Call this during pipeline startup
        """
        logger.info(f"\n{'='*70}")
        logger.info(f"🚀 INITIALIZING DATA PIPELINE")
        logger.info(f"{'='*70}\n")
        
        # Process supply chain data
        sc_path, sc_new = self.version_manager.process_csv_to_parquet(
            supply_chain_csv, 
            'supply_chain'
        )
        
        logger.info("")  # Blank line for readability
        
        # Process financial data
        fin_path, fin_new = self.version_manager.process_csv_to_parquet(
            financial_csv,
            'financial'
        )
        
        # Print summary
        self.version_manager.print_version_summary()
        
        return sc_new or fin_new  # Return True if any new version created
    
    def load_supply_chain(self) -> pd.DataFrame:
        """Load latest supply chain data from Parquet"""
        return self.version_manager.load_latest_data('supply_chain')
    
    def load_financial(self) -> pd.DataFrame:
        """Load latest financial data from Parquet"""
        return self.version_manager.load_latest_data('financial')
    
    def load_all(self) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Load both supply chain and financial data"""
        supply_chain = self.load_supply_chain()
        financial = self.load_financial()
        return supply_chain, financial
    
    def get_version_info(self):
        """Get version information for all sources"""
        return {
            'supply_chain': self.version_manager.get_latest_version('supply_chain'),
            'financial': self.version_manager.get_latest_version('financial')
        }
