terraform {
  required_version = ">= 1.4.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

variable "aws_endpoint" {
  description = "LocalStack endpoint URL"
  type        = string
  default     = "http://localstack:4566"
}

provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_requesting_account_id  = true

  endpoints {
    s3 = var.aws_endpoint
  }
}

# S3 bucket
resource "aws_s3_bucket" "medium" {
  bucket = "medium-bucket"
}

# Upload all CSV files from /data/csvs/
resource "aws_s3_object" "csv_files" {
  for_each = fileset("/data/csvs", "user-*.csv")
  
  bucket = aws_s3_bucket.medium.bucket
  key    = each.value
  source = "/data/csvs/${each.value}"
  etag   = filemd5("/data/csvs/${each.value}")
}
