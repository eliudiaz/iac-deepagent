variable "cluster_endpoint" {
  type        = string
  description = "Cluster API endpoint injected by the orchestrator from the cluster stack."
  default     = "https://127.0.0.1:6443"
}
