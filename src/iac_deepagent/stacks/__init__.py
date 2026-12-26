"""Stack discovery, simulation, and optional Terraform/OpenTofu execution."""

from iac_deepagent.stacks.registry import StackRegistry, load_stack_manifest
from iac_deepagent.stacks.simulator import SimulationRunner

__all__ = ["SimulationRunner", "StackRegistry", "load_stack_manifest"]
