"""
Lambda: process_daily_tasks (Task 5 - daily sender)

Runs daily via EventBridge at 9 AM EST.
Queries movd_client_tasks for tasks due today.
Sends messages via SES (email) and SNS (SMS).
Updates task status to sent and advances next_task_date.
"""
import os
import json
import boto3
from datetime import datetime

dynamodb = boto3.resource("dynamodb")
ses = boto3.client("ses")
sns = boto3.client("sns")
tasks_table = dynamodb.Table(os.environ["CLIENT_TASKS_TABLE"])
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "moves@movd.nyc")


def send_email(to: str, subject: str, body: str) -> bool:
    """Send email via SES."""
    if not to:
        return False
    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": subject},
                "Body": {
                    "Text": {"Data": body},
                    "Html": {"Data": f"<div style='font-family:sans-serif;max-width:600px'><p>{body}</p><br><p>— The Movd Team 🚚</p></div>"},
                },
            },
        )
        return True
    except Exception as e:
        print(f"[EMAIL] Failed to send to {to}: {e}")
        return False


def send_sms(phone: str, message: str) -> bool:
    """Send SMS via SNS."""
    if not phone:
        return False
    clean = phone.replace("-", "").replace("(", "").replace(")", "").replace(" ", "")
    if not clean.startswith("+"):
        clean = f"+1{clean}"
    try:
        sns.publish(PhoneNumber=clean, Message=message)
        return True
    except Exception as e:
        print(f"[SMS] Failed to send to {clean}: {e}")
        return False


def handler(event, context):
    """
    Query for client task records where next_task_date = today.
    For each, find unsent tasks due today, send them, mark as sent.
    """
    today = datetime.utcnow().strftime("%Y-%m-%d")
    
    # Query GSI for tasks due today
    response = tasks_table.query(
        IndexName="next_task_date-index",
        KeyConditionExpression="next_task_date = :today",
        ExpressionAttributeValues={":today": today},
    )
    
    records = response.get("Items", [])
    tasks_sent = 0
    
    for record in records:
        customer_email = record.get("customer_email", "")
        customer_phone = record.get("customer_phone", "")
        tasks = record.get("tasks", [])
        
        updated = False
        for task in tasks:
            if task.get("sent"):
                continue
            if task.get("send_date") != today:
                continue
            
            # Send via appropriate channels
            channels = task.get("channels", [])
            subject = task.get("subject", "Movd Update")
            message = task.get("message", "")
            
            if "email" in channels:
                send_email(customer_email, subject, message)
            if "sms" in channels:
                send_sms(customer_phone, message)
            
            # Check if this task should trigger a notification to Matt
            if task.get("trigger_matt"):
                send_email(
                    SENDER_EMAIL,
                    f"📞 Confirmation call needed: {record.get('customer_name', 'Customer')}",
                    f"Booking {record.get('booking_id')}: Please call {record.get('customer_name')} "
                    f"at {customer_phone} to confirm move details for {record.get('move_date')}."
                )
            
            task["sent"] = True
            task["sent_at"] = datetime.utcnow().isoformat()
            updated = True
            tasks_sent += 1
        
        if updated:
            # Find next unsent task date
            next_task = next((t for t in tasks if not t.get("sent")), None)
            next_date = next_task["send_date"] if next_task else ""
            
            tasks_table.update_item(
                Key={"pk": record["pk"]},
                UpdateExpression="SET tasks = :t, next_task_date = :nd",
                ExpressionAttributeValues={":t": tasks, ":nd": next_date},
            )
    
    print(f"[DAILY_TASKS] Processed {len(records)} records, sent {tasks_sent} tasks")
    return {"statusCode": 200, "body": json.dumps({"records": len(records), "tasks_sent": tasks_sent})}
