# DocIntel AWS Infrastructure - Production Environment
# Comprehensive AWS infrastructure deployment for DocIntel platform

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.24"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.12"
    }
  }

  backend "s3" {
    bucket         = "docintel-terraform-state"
    key            = "production/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "docintel-terraform-locks"
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Environment = "production"
      Project     = "DocIntel"
      ManagedBy   = "Terraform"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# Local variables
locals {
  name_prefix = "${var.project_name}-${var.environment}"

  common_tags = {
    Environment = var.environment
    Project     = var.project_name
    ManagedBy   = "Terraform"
    CostCenter  = var.cost_center
  }

  vpc_cidr = var.vpc_cidr
  azs      = data.aws_availability_zones.available.names

  # Subnet CIDRs
  private_subnet_cidrs = cidrsubnets(local.vpc_cidr, 2, 2, 2)
  public_subnet_cidrs  = cidrsubnets(local.vpc_cidr, 4, 4, 4)
}

data "aws_availability_zones" "available" {
  state = "available"
}

# ========================================================================
# VPC Module
# ========================================================================
module "vpc" {
  source = "../../modules/aws/vpc"

  name               = "${local.name_prefix}-vpc"
  cidr               = local.vpc_cidr
  azs                = local.azs
  private_subnet_cidrs = local.private_subnet_cidrs
  public_subnet_cidrs  = local.public_subnet_cidrs
  enable_nat_gateway   = true
  single_nat_gateway   = false
  one_nat_gateway_per_az = true
  enable_vpn_gateway   = var.enable_vpn_gateway

  tags = local.common_tags
}

# ========================================================================
# EKS Cluster Module
# ========================================================================
module "eks" {
  source = "../../modules/aws/eks"

  cluster_name    = "${local.name_prefix}-cluster"
  cluster_version = var.kubernetes_version
  vpc_id          = module.vpc.vpc_id
  subnet_ids      = module.vpc.private_subnet_ids

  cluster_endpoint_public_access  = false
  cluster_endpoint_private_access = true

  node_groups = {
    main = {
      desired_size = var.main_node_group_desired_size
      max_size     = var.main_node_group_max_size
      min_size     = var.main_node_group_min_size

      instance_types = var.main_node_instance_types
      capacity_type  = "ON_DEMAND"

      labels = {
        role = "general"
      }
    }

    spot = {
      desired_size = var.spot_node_group_desired_size
      max_size     = var.spot_node_group_max_size
      min_size     = var.spot_node_group_min_size

      instance_types = var.spot_node_instance_types
      capacity_type  = "SPOT"

      labels = {
        role = "spot"
      }

      taints = {
        spot = {
          key    = "spot"
          value  = "true"
          effect = "NO_SCHEDULE"
        }
      }
    }
  }

  tags = local.common_tags
}

# ========================================================================
# RDS PostgreSQL Module
# ========================================================================
module "rds" {
  source = "../../modules/aws/rds"

  identifier = "${local.name_prefix}-postgres"
  engine     = "postgres"
  engine_version = "16.1"

  instance_class = var.database_instance_class
  allocated_storage     = var.database_allocated_storage
  max_allocated_storage = var.database_max_allocated_storage
  storage_encrypted     = true
  multi_az              = true

  database_name   = "docintel"
  master_username = "docintel"
  port            = 5432

  vpc_security_group_ids = [module.vpc.database_sg_id]
  db_subnet_group_name   = module.vpc.database_subnet_group_name

  backup_retention_period = var.backup_retention_period
  backup_window          = "03:00-04:00"
  maintenance_window     = "Mon:04:00-Mon:05:00"

  performance_insights_enabled = true
  monitoring_interval         = 60
  monitoring_role_name        = "${local.name_prefix}-rds-monitoring"

  tags = local.common_tags
}

# ========================================================================
# ElastiCache Redis Module
# ========================================================================
module "redis" {
  source = "../../modules/aws/redis"

  cluster_id           = "${local.name_prefix}-redis"
  engine               = "redis"
  engine_version       = "7.0"
  node_type            = var.redis_node_type
  num_cache_nodes      = var.redis_num_nodes
  port                 = 6379

  parameter_group_name = "default.redis7"
  subnet_group_name    = module.vpc.redis_subnet_group_name
  security_group_ids   = [module.vpc.redis_sg_id]

  automatic_failover_enabled = true
  multi_az_enabled           = true

  snapshot_retention_limit   = var.redis_snapshot_retention_days
  snapshot_window           = "02:00-03:00"
  maintenance_window        = "sun:03:00-sun:04:00"

  tags = local.common_tags
}

# ========================================================================
# S3 Module
# ========================================================================
module "s3" {
  source = "../../modules/aws/s3"

  buckets = {
    raw-artifacts = {
      name        = "${local.name_prefix}-raw-artifacts"
      versioning  = true
      lifecycle_rules = [
        {
          id      = "archive-old-files"
          enabled = true
          transition = {
            days          = 30
            storage_class = "STANDARD_IA"
          }
          expiration = {
            days = 365
          }
        }
      ]
    }

    parsed-artifacts = {
      name        = "${local.name_prefix}-parsed-artifacts"
      versioning  = true
      lifecycle_rules = [
        {
          id      = "archive-old-files"
          enabled = true
          transition = {
            days          = 90
            storage_class = "STANDARD_IA"
          }
          expiration = {
            days = 730
          }
        }
      ]
    }

    previews = {
      name        = "${local.name_prefix}-previews"
      versioning  = false
      lifecycle_rules = [
        {
          id      = "cleanup-old-previews"
          enabled = true
          expiration = {
            days = 90
          }
        }
      ]
    }

    backups = {
      name        = "${local.name_prefix}-backups"
      versioning  = true
      lifecycle_rules = [
        {
          id      = "archive-backups"
          enabled = true
          transition = {
            days          = 30
            storage_class = "GLACIER"
          }
          expiration = {
            days = 1825
          }
        }
      ]
    }
  }

  tags = local.common_tags
}

# ========================================================================
# Application Load Balancer
# ========================================================================
module "alb" {
  source = "../../modules/aws/alb"

  name       = "${local.name_prefix}-alb"
  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.public_subnet_ids

  security_group_ids = [module.vpc.alb_sg_id]

  enable_deletion_protection = true
  enable_http2              = true
  enable_cross_zone_load_balancing = true

  certificate_arn = var.acm_certificate_arn

  target_groups = {
    api = {
      name        = "api-target"
      port        = 8000
      protocol    = "HTTP"
      target_type = "ip"

      health_check = {
        enabled             = true
        healthy_threshold   = 2
        interval            = 30
        matcher             = "200-399"
        path                = "/healthz"
        port                = "traffic-port"
        protocol            = "HTTP"
        timeout             = 5
        unhealthy_threshold = 3
      }
    }

    web = {
      name        = "web-target"
      port        = 3000
      protocol    = "HTTP"
      target_type = "ip"

      health_check = {
        enabled             = true
        healthy_threshold   = 2
        interval            = 30
        matcher             = "200-399"
        path                = "/api/health"
        port                = "traffic-port"
        protocol            = "HTTP"
        timeout             = 5
        unhealthy_threshold = 3
      }
    }
  }

  listeners = {
    https = {
      port     = 443
      protocol = "HTTPS"

      certificate_arn = var.acm_certificate_arn

      default_action = {
        type = "fixed-response"
        fixed_response = {
          content_type = "text/plain"
          message_body = "DocIntel Platform"
          status_code  = "200"
        }
      }
    }

    http = {
      port     = 80
      protocol = "HTTP"

      default_action = {
        type = "redirect"
        redirect = {
          port        = "443"
          protocol    = "HTTPS"
          status_code = "HTTP_301"
        }
      }
    }
  }

  tags = local.common_tags
}

# ========================================================================
# CloudWatch and Monitoring
# ========================================================================
module "cloudwatch" {
  source = "../../modules/aws/cloudwatch"

  log_groups = {
    api = {
      name              = "/aws/eks/${local.name_prefix}-cluster/api"
      retention_in_days = 30
    }

    workers = {
      name              = "/aws/eks/${local.name_prefix}-cluster/workers"
      retention_in_days = 30
    }

    application = {
      name              = "/aws/eks/${local.name_prefix}-cluster/application"
      retention_in_days = 7
    }
  }

  alarm_actions = [var.sns_topic_arn]
  tags = local.common_tags
}

# ========================================================================
# Security and IAM
# ========================================================================
module "security" {
  source = "../../modules/aws/security"

  eks_cluster_name = module.eks.cluster_name
  vpc_id          = module.vpc.vpc_id
  private_subnet_ids = module.vpc.private_subnet_ids

  tags = local.common_tags
}

# ========================================================================
# Outputs
# ========================================================================
output "cluster_endpoint" {
  description = "EKS cluster API endpoint"
  value       = module.eks.cluster_endpoint
}

output "cluster_name" {
  description = "EKS cluster name"
  value       = module.eks.cluster_name
}

output "region" {
  description = "AWS region"
  value       = data.aws_region.current.name
}

output "vpc_id" {
  description = "VPC ID"
  value       = module.vpc.vpc_id
}

output "alb_dns_name" {
  description = "ALB DNS name"
  value       = module.alb.dns_name
}

output "database_endpoint" {
  description = "RDS endpoint"
  value       = module.rds.endpoint
}

output "redis_endpoint" {
  description = "Redis endpoint"
  value       = module.redis.endpoint
}

output "s3_buckets" {
  description = "S3 bucket names"
  value       = module.s3.bucket_names
}