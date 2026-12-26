terraform {
  required_version = ">= 1.5.0"
  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
  }
}

locals {
  tags = {
    owner       = "platform"
    environment = "demo"
    project     = "iac-deepagent"
  }
}

# Local stand-in for a kind cluster. No cloud credentials are required.
resource "local_file" "kind_config" {
  filename = "${path.module}/.generated/kind-cluster.json"
  content = jsonencode({
    name             = "demo"
    vpc_id           = var.vpc_id
    kubernetes       = "1.31"
    api_access_cidr  = "10.42.0.0/16"
    endpoint         = "https://127.0.0.1:6443"
    encrypted_etcd   = true
    tags             = local.tags
  })
}
