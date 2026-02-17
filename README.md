# Movd Operations Automation

CDK + Lambda project (Python 3.12, us-east-1) for automating Movd.nyc operations.

## Systems

1. **Box Delivery Tracking** - Auto-order box kits based on booking tier
2. **Mover Payout Calculator** - Calculate payouts + send reminders for pending payments
3. **Mover Reminders** - SMS reminders at 3-day, 1-day, and day-of intervals
4. **Client Task System** - Personalized task timeline from booking to post-move review
5. **Review Collection** - Post-move review follow-ups with $15 Amazon gift card incentive

## Architecture

- **Runtime:** Python 3.12 Lambdas
- **Infrastructure:** AWS CDK (Python)
- **Region:** us-east-1
- **Tables:** movd_box_deliveries, movd_payouts, movd_client_tasks, movd_reviews
- **Triggers:** DynamoDB Streams (movd_booked_jobs), EventBridge (daily 9 AM EST)
- **Notifications:** SES (email), SNS/Twilio (SMS)

## Setup

```bash
cd cdk
pip install -r requirements.txt
cdk synth
cdk deploy  # DO NOT deploy without Matt's review
```

## ⚠️ Needs Matt's Input
- Amazon Business account credentials for box ordering API
- Amazon Gift Card API credentials for review incentives
- Twilio account SID/auth token for SMS
- SES verified sender email
- Mover margin percentage (currently 70/30 split)
- Google Business review link URL

## Frontend Changes (separate PRs)
- `feature/apartment-number-capture` - Ensure apartment/unit captured in booking flow
- `feature/job-page-payout-updates` - Show payout breakdown on job page
- `feature/mover-job-improvements` - Mover checklist + duty reminders on job page
