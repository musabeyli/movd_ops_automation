#!/usr/bin/env python3
"""
CDK App entry point for Movd Operations Automation.
Deploys all Lambda functions, DynamoDB tables, and EventBridge rules.
Region: us-east-1
"""
import aws_cdk as cdk
from stacks.ops_automation_stack import MovdOpsAutomationStack

app = cdk.App()
MovdOpsAutomationStack(
    app,
    "MovdOpsAutomationStack",
    env=cdk.Environment(region="us-east-1"),
    description="Movd.nyc Operations Automation - Box tracking, payouts, reminders, client tasks, reviews",
)
app.synth()
