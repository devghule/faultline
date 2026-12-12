# One-time setup (ADR 0010): the Object Storage bucket that holds the main stack's state,
# plus an S3-compatible key for it. Uses local state on purpose (it is the bootstrap).
#   terraform init && terraform apply
#   terraform output -raw backend_hcl > ../oci/backend.hcl
terraform {
  required_version = ">= 1.9"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = "~> 7.0"
    }
  }
}

variable "tenancy_ocid" { type = string }
variable "user_ocid" { type = string }
variable "fingerprint" { type = string }
variable "private_key_path" { type = string }
variable "region" { type = string }
variable "compartment_ocid" { type = string }

provider "oci" {
  tenancy_ocid     = var.tenancy_ocid
  user_ocid        = var.user_ocid
  fingerprint      = var.fingerprint
  private_key_path = var.private_key_path
  region           = var.region
}

data "oci_objectstorage_namespace" "ns" {
  compartment_id = var.tenancy_ocid
}

resource "oci_objectstorage_bucket" "tfstate" {
  compartment_id = var.compartment_ocid
  namespace      = data.oci_objectstorage_namespace.ns.namespace
  name           = "faultline-tfstate"
  access_type    = "NoPublicAccess"
  versioning     = "Enabled"
}

# Nightly database dumps (ADR 0017). The backup CronJob prunes dumps older than 14 days itself.
resource "oci_objectstorage_bucket" "db_backups" {
  compartment_id = var.compartment_ocid
  namespace      = data.oci_objectstorage_namespace.ns.namespace
  name           = "faultline-db-backups"
  access_type    = "NoPublicAccess"
}

resource "oci_identity_customer_secret_key" "tfstate" {
  user_id      = var.user_ocid
  display_name = "faultline-tfstate"
}

# Same S3-compatible key as the state bucket (OCI allows two per user). Put these in .env as
# BACKUP_S3_ACCESS_KEY_ID / BACKUP_S3_SECRET_ACCESS_KEY before make-secrets.sh.
output "backup_settings" {
  sensitive = true
  value = {
    endpoint          = "https://${data.oci_objectstorage_namespace.ns.namespace}.compat.objectstorage.${var.region}.oraclecloud.com"
    region            = var.region
    bucket            = oci_objectstorage_bucket.db_backups.name
    access_key_id     = oci_identity_customer_secret_key.tfstate.id
    secret_access_key = oci_identity_customer_secret_key.tfstate.key
  }
}

output "backend_hcl" {
  sensitive = true
  value     = <<-EOT
    bucket                      = "${oci_objectstorage_bucket.tfstate.name}"
    key                         = "oci/terraform.tfstate"
    region                      = "${var.region}"
    endpoints                   = { s3 = "https://${data.oci_objectstorage_namespace.ns.namespace}.compat.objectstorage.${var.region}.oraclecloud.com" }
    access_key                  = "${oci_identity_customer_secret_key.tfstate.id}"
    secret_key                  = "${oci_identity_customer_secret_key.tfstate.key}"
    skip_region_validation      = true
    skip_credentials_validation = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
    use_path_style              = true
  EOT
}
