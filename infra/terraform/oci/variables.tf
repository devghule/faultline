variable "tenancy_ocid" {
  type        = string
  description = "Tenancy OCID (Profile > Tenancy)."
}

variable "user_ocid" {
  type        = string
  description = "User OCID that owns the API key."
}

variable "fingerprint" {
  type        = string
  description = "Fingerprint of the API signing key."
}

variable "private_key_path" {
  type        = string
  description = "Path to the API signing private key (never committed)."
}

variable "region" {
  type        = string
  description = "Home region, e.g. ap-mumbai-1 or ap-hyderabad-1."
}

variable "compartment_ocid" {
  type        = string
  description = "Compartment for all resources (the tenancy OCID works for a personal account)."
}

variable "ssh_public_key" {
  type        = string
  description = "SSH public key for the ubuntu user."
}

variable "admin_cidr" {
  type        = string
  description = "Your public IP as a /32: the only source allowed to SSH and reach the Kubernetes API."

  validation {
    condition     = can(cidrhost(var.admin_cidr, 0)) && var.admin_cidr != "0.0.0.0/0"
    error_message = "admin_cidr must be a CIDR and must not be 0.0.0.0/0."
  }
}

# Always Free: up to 4 OCPUs and 24 GB across A1 instances, 200 GB block storage.
variable "ocpus" {
  type    = number
  default = 4
}

variable "memory_gb" {
  type    = number
  default = 24
}

variable "boot_volume_gb" {
  type    = number
  default = 100
}

variable "k3s_version" {
  type    = string
  default = "v1.33.5+k3s1"
}
