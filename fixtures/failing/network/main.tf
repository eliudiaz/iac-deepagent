terraform {
  required_version = ">= 1.5.0"
  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
  }
}

# Intentionally non-compliant fixture for policy tests.
resource "local_file" "vpc" {
  filename = "${path.module}/.generated/vpc.json"
  content = jsonencode({
    cidr      = "8.8.0.0/16"
    ssh_cidr  = "0.0.0.0/0"
    from_port = 22
    encrypted = false
  })
}

# The policy scanner looks for these literals in Terraform sources.
# cidr_blocks = ["0.0.0.0/0"]
# from_port = 22
# encrypted = false
