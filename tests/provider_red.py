# SPDX-License-Identifier: Apache-2.0
"""Reproduce the missing profile against the specific, extracted 1.0 release."""
import sys,os
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from relay import VERSION
from relay.contracts import Problem
from shared.config import provider
assert VERSION=="1.0.0-eval"
os.environ['RELAY_PROVIDER']='routed'
try:
    provider()
except Problem as error:
    print("reproduced",VERSION,error)
else: raise AssertionError("Expected a missing provider")
