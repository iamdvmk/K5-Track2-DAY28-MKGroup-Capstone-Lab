import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'services/tools'))
os.environ.setdefault('JWT_SECRET', 'cp4-test-secret-only-not-for-real-use')
os.environ.setdefault('A2A_TOKEN', 'cp4-test-a2a-token')
