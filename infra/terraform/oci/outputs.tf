output "public_ip" {
  description = "Point the DuckDNS subdomain here."
  value       = oci_core_instance.k3s.public_ip
}

output "ssh" {
  value = "ssh ubuntu@${oci_core_instance.k3s.public_ip}"
}

output "next_step" {
  value = "bash scripts/cluster/bootstrap.sh ${oci_core_instance.k3s.public_ip}"
}
