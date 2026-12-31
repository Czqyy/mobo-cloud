output "alb_dns_name" {
  description = "Public ALB DNS endpoint"
  value       = aws_lb.inference_alb.dns_name
}

output "asg_name" {
  description = "ASG identifier"
  value       = aws_autoscaling_group.fleet.name
}

output "instance" {
  description = "Instance type"
  value       = var.instance_type
}

output "asg_min_size" {
  description = "Minimum number of instances"
  value       = var.asg_min_size
}

output "asg_max_size" {
  description = "Maximum number of instances"
  value       = var.asg_max_size
}

output "region" {
  description = "AWS service region"
  value       = var.aws_region
}
