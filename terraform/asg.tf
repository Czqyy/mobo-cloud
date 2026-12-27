# Custom ami data resource
data "aws_ami" "inference_ami" {
  most_recent = true
  owners      = ["self"]

  filter {
    name   = "name"
    values = [var.ami_name]
  }
}

# Worker Launch Template
resource "aws_launch_template" "worker" {
  name_prefix   = "inference-worker-"
  image_id      = data.aws_ami.inference_ami.id
  instance_type = var.instance_type
  key_name      = var.worker_ssh_key_name

  vpc_security_group_ids = [aws_security_group.worker_sg.id]

  # Enable detailed monitoring for 1-min metrics
  monitoring {
    enabled = true
  }
}

# ASG
resource "aws_autoscaling_group" "fleet" {
  name_prefix               = "inference-fleet-"
  min_size                  = var.asg_min_size
  max_size                  = var.asg_max_size
  vpc_zone_identifier       = [aws_subnet.cluster_a.id, aws_subnet.cluster_b.id]
  target_group_arns         = [aws_lb_target_group.inference_tg.arn]
  health_check_type         = "ELB"
  health_check_grace_period = 120

  launch_template {
    id      = aws_launch_template.worker.id
    version = "$Latest"
  }

  lifecycle {
    ignore_changes = [desired_capacity]
  }

  # For monitoring live number of instances
  enabled_metrics     = ["GroupTotalInstances"]
  metrics_granularity = "1Minute"
}

# CPU step scaling policies
resource "aws_autoscaling_policy" "cpu_scale_out" {
  name                      = "cpu-scale-out"
  autoscaling_group_name    = aws_autoscaling_group.fleet.name
  policy_type               = "StepScaling"
  adjustment_type           = "ChangeInCapacity"
  metric_aggregation_type   = "Average"
  estimated_instance_warmup = var.instance_warmup

  step_adjustment {
    scaling_adjustment          = 1
    metric_interval_lower_bound = 0
    metric_interval_upper_bound = 10
  }

  step_adjustment {
    scaling_adjustment          = 2
    metric_interval_lower_bound = 10
    metric_interval_upper_bound = 20
  }

  step_adjustment {
    scaling_adjustment          = 3
    metric_interval_lower_bound = 20
  }
}

resource "aws_autoscaling_policy" "cpu_scale_in" {
  name                      = "cpu-scale-in"
  autoscaling_group_name    = aws_autoscaling_group.fleet.name
  policy_type               = "StepScaling"
  adjustment_type           = "ChangeInCapacity"
  metric_aggregation_type   = "Average"
  estimated_instance_warmup = var.instance_warmup

  step_adjustment {
    scaling_adjustment          = -1
    metric_interval_upper_bound = 0
    metric_interval_lower_bound = -10
  }

  step_adjustment {
    scaling_adjustment          = -2
    metric_interval_upper_bound = -10
    metric_interval_lower_bound = -20
  }

  step_adjustment {
    scaling_adjustment          = -3
    metric_interval_upper_bound = -20
  }
}

resource "aws_cloudwatch_metric_alarm" "cpu_high" {
  alarm_name          = "inference-fleet-cpu-high"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  metric_name         = "CPUUtilization"
  namespace           = "AWS/EC2"
  period              = 60
  statistic           = "Average"
  threshold           = var.target_cpu
  unit                = "Percent"

  dimensions = {
    AutoScalingGroupName = aws_autoscaling_group.fleet.name
  }

  alarm_actions = [aws_autoscaling_policy.cpu_scale_out.arn]
}

resource "aws_cloudwatch_metric_alarm" "cpu_low" {
  alarm_name          = "inference-fleet-cpu-low"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  metric_name         = "CPUUtilization"
  namespace           = "AWS/EC2"
  period              = 60
  statistic           = "Average"
  threshold           = max(var.target_cpu - 5, 0) # Margin to avoid flapping
  unit                = "Percent"

  dimensions = {
    AutoScalingGroupName = aws_autoscaling_group.fleet.name
  }

  alarm_actions = [aws_autoscaling_policy.cpu_scale_in.arn]
}