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
    s3      = var.aws_endpoint
    iam     = var.aws_endpoint
    lambda  = var.aws_endpoint
    logs    = var.aws_endpoint
    kinesis = var.aws_endpoint
    sts     = var.aws_endpoint
  }
}

variable "raw_bucket_name" {
  default = "test-raw"
}

variable "kinesis_stream" {
  default = "user-events"
}

# 1) S3 bucket for raw
resource "aws_s3_bucket" "raw" {
  bucket = var.raw_bucket_name
}

# 2) IAM assume role policy (FIXED BLOCK FORMAT)
data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda_role" {
  name               = "test-role-login-writer"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

# 3) Inline policy for Lambda (FIXED BLOCK FORMAT)
data "aws_iam_policy_document" "lambda_policy" {
  statement {
    sid     = "S3Write"
    actions = ["s3:PutObject", "s3:PutObjectAcl"]
    resources = [
      "${aws_s3_bucket.raw.arn}/*"
    ]
  }

  statement {
    sid     = "Logs"
    actions = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["*"]
  }

  statement {
    sid     = "KinesisRead"
    actions = ["kinesis:GetRecords", "kinesis:GetShardIterator", "kinesis:DescribeStream", "kinesis:ListStreams"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "lambda_inline" {
  name   = "test-login-writer-inline"
  role   = aws_iam_role.lambda_role.id
  policy = data.aws_iam_policy_document.lambda_policy.json
}

# 4) Lambda function (expects lambda_login.zip to exist alongside infra.tf)
resource "aws_lambda_function" "login_writer" {
  function_name    = "test-login-writer"
  role             = aws_iam_role.lambda_role.arn
  handler          = "handler.handler"
  runtime          = "python3.11"
  filename         = "${path.module}/lambda_login.zip"
  source_code_hash = filebase64sha256("${path.module}/lambda_login.zip")
  timeout          = 60
  memory_size      = 256

  environment {
    variables = {
      RAW_BUCKET        = var.raw_bucket_name
      POSTGRES_HOST     = "client"     # Docker DNS name on your compose network
      POSTGRES_PORT     = "5432"
      POSTGRES_DB       = "testdb"
      POSTGRES_USER     = "testuser"
      POSTGRES_PASSWORD = "testpass"
    }
  }
}

# (Optional) Pre-create the log group to control retention
resource "aws_cloudwatch_log_group" "lambda_logs" {
  name              = "/aws/lambda/${aws_lambda_function.login_writer.function_name}"
  retention_in_days = 7
}

# 5) Event source mapping: Kinesis -> Lambda
resource "aws_lambda_event_source_mapping" "kinesis_source" {
  event_source_arn  = "arn:aws:kinesis:us-east-1:000000000000:stream/${var.kinesis_stream}"
  function_name     = aws_lambda_function.login_writer.arn
  starting_position = "LATEST"
  maximum_retry_attempts = 2
}
