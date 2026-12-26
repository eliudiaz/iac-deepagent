variable "vpc_id" {
  type        = string
  description = "VPC identifier injected by the orchestrator from the network stack."
  default     = "vpc-demo"
}
