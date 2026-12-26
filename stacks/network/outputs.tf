output "vpc_id" {
  value = local.vpc_id
}

output "vpc_cidr" {
  value = "10.42.0.0/16"
}

output "private_subnet_ids" {
  value = ["subnet-private-a", "subnet-private-b"]
}
