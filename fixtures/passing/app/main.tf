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

resource "local_file" "app_manifest" {
  filename = "${path.module}/.generated/app.json"
  content = jsonencode({
    name              = "web"
    cluster_endpoint  = var.cluster_endpoint
    image             = "ghcr.io/example/iac-deepagent-web:0.1.0"
    replicas          = 2
    privileged        = false
    host_network      = false
    bucket_acl        = "private"
    encrypted         = true
    versioning        = true
    logging           = true
    tags              = local.tags
  })
}
