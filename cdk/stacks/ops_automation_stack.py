"""
CDK Stack: Movd Operations Automation

Creates:
- DynamoDB tables: movd_box_deliveries, movd_payouts, movd_client_tasks, movd_reviews
- Lambda functions for each automation task
- EventBridge rules for daily triggers (9 AM EST)
- DynamoDB Stream trigger on movd_booked_jobs for new bookings
- IAM roles with least-privilege permissions
"""
from aws_cdk import (
    Stack,
    Duration,
    RemovalPolicy,
    aws_lambda as _lambda,
    aws_dynamodb as dynamodb,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_ses as ses,
    aws_lambda_event_sources as event_sources,
)
from constructs import Construct


class MovdOpsAutomationStack(Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # ──────────────────────────────────────────────
        # DynamoDB Tables
        # ──────────────────────────────────────────────

        # Table: movd_box_deliveries
        # Tracks box kit orders per booking
        box_deliveries_table = dynamodb.Table(
            self, "BoxDeliveries",
            table_name="movd_box_deliveries",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )

        # Table: movd_payouts
        # Tracks mover payout calculations and payment status
        payouts_table = dynamodb.Table(
            self, "Payouts",
            table_name="movd_payouts",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )
        # GSI for querying pending payouts by status
        payouts_table.add_global_secondary_index(
            index_name="status-due_date-index",
            partition_key=dynamodb.Attribute(name="status", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="due_date", type=dynamodb.AttributeType.STRING),
        )

        # Table: movd_client_tasks
        # Personalized task timeline per booking
        client_tasks_table = dynamodb.Table(
            self, "ClientTasks",
            table_name="movd_client_tasks",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )
        # GSI for querying tasks due today
        client_tasks_table.add_global_secondary_index(
            index_name="next_task_date-index",
            partition_key=dynamodb.Attribute(name="next_task_date", type=dynamodb.AttributeType.STRING),
        )

        # Table: movd_reviews
        # Tracks review collection and gift card incentives
        reviews_table = dynamodb.Table(
            self, "Reviews",
            table_name="movd_reviews",
            partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.RETAIN,
        )
        # GSI for querying by follow-up date
        reviews_table.add_global_secondary_index(
            index_name="next_followup_date-index",
            partition_key=dynamodb.Attribute(name="next_followup_date", type=dynamodb.AttributeType.STRING),
        )

        # ──────────────────────────────────────────────
        # Reference to existing movd_booked_jobs table
        # ──────────────────────────────────────────────
        booked_jobs_table = dynamodb.Table.from_table_name(
            self, "BookedJobs", "movd_booked_jobs"
        )

        # ──────────────────────────────────────────────
        # Common Lambda environment variables
        # ──────────────────────────────────────────────
        common_env = {
            "BOX_DELIVERIES_TABLE": box_deliveries_table.table_name,
            "PAYOUTS_TABLE": payouts_table.table_name,
            "CLIENT_TASKS_TABLE": client_tasks_table.table_name,
            "REVIEWS_TABLE": reviews_table.table_name,
            "BOOKED_JOBS_TABLE": "movd_booked_jobs",
            "SENDER_EMAIL": "moves@movd.nyc",  # Matt to verify SES identity
            "GOOGLE_REVIEW_URL": "https://g.page/r/movd-nyc/review",  # Matt to update
            "INTERNAL_REVIEW_URL": "https://movd.nyc/review",  # Matt to update
            "MOVER_MARGIN_PERCENT": "30",  # Movd keeps 30%, mover gets 70%
        }

        # ──────────────────────────────────────────────
        # Lambda: process_booking (Task 1 + 5 + 6)
        # Triggered by DynamoDB stream on movd_booked_jobs
        # Creates box delivery order, client tasks, and review tracking
        # ──────────────────────────────────────────────
        process_booking_fn = _lambda.Function(
            self, "ProcessBooking",
            function_name="movd_process_booking",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="process_booking.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(30),
            environment=common_env,
        )
        box_deliveries_table.grant_read_write_data(process_booking_fn)
        client_tasks_table.grant_read_write_data(process_booking_fn)
        reviews_table.grant_read_write_data(process_booking_fn)
        booked_jobs_table.grant_read_data(process_booking_fn)

        # NOTE: To enable DynamoDB stream trigger, the source table needs streams enabled.
        # Uncomment below after verifying movd_booked_jobs has streams enabled:
        # process_booking_fn.add_event_source(
        #     event_sources.DynamoEventSource(
        #         booked_jobs_table,
        #         starting_position=_lambda.StartingPosition.LATEST,
        #         batch_size=1,
        #     )
        # )

        # ──────────────────────────────────────────────
        # Lambda: calculate_mover_payout (Task 2)
        # Triggered by DynamoDB stream or invoked after job completion
        # ──────────────────────────────────────────────
        calculate_payout_fn = _lambda.Function(
            self, "CalculatePayout",
            function_name="movd_calculate_mover_payout",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="calculate_mover_payout.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(30),
            environment=common_env,
        )
        payouts_table.grant_read_write_data(calculate_payout_fn)
        booked_jobs_table.grant_read_data(calculate_payout_fn)

        # ──────────────────────────────────────────────
        # Lambda: check_pending_payouts (Task 2 - daily reminder)
        # Runs daily at 9 AM EST via EventBridge
        # ──────────────────────────────────────────────
        check_payouts_fn = _lambda.Function(
            self, "CheckPendingPayouts",
            function_name="movd_check_pending_payouts",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="check_pending_payouts.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(60),
            environment=common_env,
        )
        payouts_table.grant_read_write_data(check_payouts_fn)
        check_payouts_fn.add_to_role_policy(
            iam.PolicyStatement(actions=["ses:SendEmail", "ses:SendRawEmail"], resources=["*"])
        )

        # ──────────────────────────────────────────────
        # Lambda: send_mover_reminders (Task 4)
        # Runs daily — sends SMS reminders to movers at 3-day, 1-day, day-of intervals
        # ──────────────────────────────────────────────
        mover_reminders_fn = _lambda.Function(
            self, "SendMoverReminders",
            function_name="movd_send_mover_reminders",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="send_mover_reminders.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(60),
            environment=common_env,
        )
        booked_jobs_table.grant_read_data(mover_reminders_fn)
        mover_reminders_fn.add_to_role_policy(
            iam.PolicyStatement(actions=["sns:Publish"], resources=["*"])
        )

        # ──────────────────────────────────────────────
        # Lambda: process_daily_tasks (Task 5 - daily sender)
        # Runs daily — checks client tasks due today, sends emails/SMS
        # ──────────────────────────────────────────────
        daily_tasks_fn = _lambda.Function(
            self, "ProcessDailyTasks",
            function_name="movd_process_daily_tasks",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="process_daily_tasks.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(120),
            environment=common_env,
        )
        client_tasks_table.grant_read_write_data(daily_tasks_fn)
        booked_jobs_table.grant_read_data(daily_tasks_fn)
        daily_tasks_fn.add_to_role_policy(
            iam.PolicyStatement(actions=["ses:SendEmail", "ses:SendRawEmail", "sns:Publish"], resources=["*"])
        )

        # ──────────────────────────────────────────────
        # Lambda: review_followup (Task 6 - daily check)
        # Runs daily — sends review follow-ups at 3, 7, 14 days post-move
        # ──────────────────────────────────────────────
        review_followup_fn = _lambda.Function(
            self, "ReviewFollowup",
            function_name="movd_review_followup",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="review_followup.handler",
            code=_lambda.Code.from_asset("../lambdas"),
            timeout=Duration.seconds(60),
            environment=common_env,
        )
        reviews_table.grant_read_write_data(review_followup_fn)
        booked_jobs_table.grant_read_data(review_followup_fn)
        review_followup_fn.add_to_role_policy(
            iam.PolicyStatement(actions=["ses:SendEmail", "ses:SendRawEmail", "sns:Publish"], resources=["*"])
        )

        # ──────────────────────────────────────────────
        # EventBridge: Daily 9 AM EST rule
        # Triggers payout checks, mover reminders, client tasks, and review follow-ups
        # ──────────────────────────────────────────────
        daily_rule = events.Rule(
            self, "DailyOpsRule",
            rule_name="movd-daily-ops-9am",
            schedule=events.Schedule.cron(minute="0", hour="14", month="*", week_day="*", year="*"),
            # 14:00 UTC = 9:00 AM EST (10 AM EDT during summer)
            description="Daily 9 AM EST trigger for Movd operations automation",
        )
        daily_rule.add_target(targets.LambdaFunction(check_payouts_fn))
        daily_rule.add_target(targets.LambdaFunction(mover_reminders_fn))
        daily_rule.add_target(targets.LambdaFunction(daily_tasks_fn))
        daily_rule.add_target(targets.LambdaFunction(review_followup_fn))
