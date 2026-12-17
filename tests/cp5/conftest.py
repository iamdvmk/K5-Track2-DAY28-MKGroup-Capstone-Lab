import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'services/agent'))
os.environ.setdefault('JWT_SECRET','cp5-test-secret-not-for-production')
