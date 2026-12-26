terraform {
  required_version = ">= 1.5.0"
  required_providers {
    local = {
      source  = "hashicorp/local"
      version = "~> 2.5"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

resource "random_id" "vpc" {
  byte_length = 4
}

locals {
  vpc_id = "vpc-${random_id.vpc.hex}"
  tags = {
    owner       = "platform"
    environment = "demo"
    project     = "iac-deepagent"
  }
}

resource "local_file" "vpc" {
  filename = "${path.module}/.generated/vpc.json"
  content = jsonencode({
    vpc_id     = local.vpc_id
    cidr       = "10.42.0.0/16"
    subnets    = ["10.42.1.0/24", "10.42.2.0/24"]
    ssh_cidr   = "10.42.0.0/16"
    api_cidr   = "10.42.0.0/16"
    encrypted  = true
    tags       = local.tags
  })
}
