resource "oci_core_vcn" "faultline" {
  compartment_id = var.compartment_ocid
  cidr_blocks    = ["10.42.0.0/16"]
  display_name   = "faultline"
  dns_label      = "faultline"
}

resource "oci_core_internet_gateway" "faultline" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.faultline.id
  display_name   = "faultline"
}

resource "oci_core_route_table" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.faultline.id
  display_name   = "public"

  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_internet_gateway.faultline.id
  }
}

# Public: HTTP/HTTPS (Traefik ingress, Let's Encrypt HTTP-01). Owner only: SSH and the
# Kubernetes API. Everything else (chaos endpoints, Toxiproxy, databases) stays closed.
resource "oci_core_security_list" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.faultline.id
  display_name   = "public"

  egress_security_rules {
    destination = "0.0.0.0/0"
    protocol    = "all"
  }

  dynamic "ingress_security_rules" {
    for_each = { http = 80, https = 443 }
    content {
      description = ingress_security_rules.key
      source      = "0.0.0.0/0"
      protocol    = "6"
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }

  dynamic "ingress_security_rules" {
    for_each = { ssh = 22, kubernetes-api = 6443 }
    content {
      description = ingress_security_rules.key
      source      = var.admin_cidr
      protocol    = "6"
      tcp_options {
        min = ingress_security_rules.value
        max = ingress_security_rules.value
      }
    }
  }

  ingress_security_rules {
    description = "ICMP path MTU discovery"
    source      = "0.0.0.0/0"
    protocol    = "1"
    icmp_options {
      type = 3
      code = 4
    }
  }
}

resource "oci_core_subnet" "public" {
  compartment_id    = var.compartment_ocid
  vcn_id            = oci_core_vcn.faultline.id
  cidr_block        = "10.42.1.0/24"
  display_name      = "public"
  dns_label         = "public"
  route_table_id    = oci_core_route_table.public.id
  security_list_ids = [oci_core_security_list.public.id]
}
