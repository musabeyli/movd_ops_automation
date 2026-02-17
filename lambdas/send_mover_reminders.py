"""
Lambda: send_mover_reminders (Task 4)

Runs daily via EventBridge. Sends SMS reminders to movers:
- 3 days before move: Get COI and paperwork ready
- 1 day before move: Tomorrow's move details + crew info
- Day of move: Checklist reminder

Uses SNS for SMS delivery. Can be swapped for Twilio if preferred.
"""
import os
import json
import boto3
from datetime import datetime, timedelta

dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")
booked_jobs_table = dynamodb.Table(os.environ["BOOKED_JOBS_TABLE"])


def send_sms(phone: str, message: str) -> None:
    """
    Send SMS via SNS.
    
    NOTE: For production, consider Twilio for better delivery tracking.
    SNS SMS has daily spend limits that need to be raised via AWS support.
    """
    if not phone:
        print(f"[SMS] No phone number, skipping: {message[:50]}...")
        return
    
    # Ensure phone starts with +1 for US numbers
    clean_phone = phone.replace("-", "").replace("(", "").replace(")", "").replace(" ", "")
    if not clean_phone.startswith("+"):
        clean_phone = f"+1{clean_phone}"
    
    try:
        sns.publish(
            PhoneNumber=clean_phone,
            Message=message,
            MessageAttributes={
                "AWS.SNS.SMS.SenderID": {"DataType": "String", "StringValue": "Movd"},
                "AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"},
            },
        )
        print(f"[SMS] Sent to {clean_phone}: {message[:60]}...")
    except Exception as e:
        print(f"[SMS] Failed to send to {clean_phone}: {e}")


def handler(event, context):
    """
    Scan booked jobs for upcoming moves and send appropriate reminders.
    
    Checks for moves happening in 3 days, 1 day, and today.
    """
    today = datetime.utcnow().date()
    target_dates = {
        "3_day": (today + timedelta(days=3)).isoformat(),
        "1_day": (today + timedelta(days=1)).isoformat(),
        "day_of": today.isoformat(),
    }
    
    # Scan for jobs on each target date
    # NOTE: In production, use a GSI on moveDate for efficiency instead of scan
    response = booked_jobs_table.scan()
    all_jobs = response.get("Items", [])
    
    reminders_sent = 0
    
    for job in all_jobs:
        move_date = str(job.get("moveDate", "") or job.get("date", ""))[:10]
        mover_phone = job.get("moverPhone", "") or job.get("assignedMoverPhone", "")
        mover_name = job.get("moverName", "") or job.get("assignedMoverName", "Mover")
        customer_name = job.get("contactName") or job.get("customerName", "Customer")
        
        pickup = job.get("pickupLocation", {})
        dropoff = job.get("dropoffLocation", {})
        pickup_addr = pickup.get("street", "Pickup") if isinstance(pickup, dict) else str(pickup)
        dropoff_addr = dropoff.get("street", "Dropoff") if isinstance(dropoff, dict) else str(dropoff)
        
        arrival_time = job.get("preferredArrivalTime", "AM")
        crew_names = job.get("crewNames", "your crew")
        
        if move_date == target_dates["3_day"]:
            send_sms(
                mover_phone,
                f"Reminder: Move for {customer_name} on {move_date}. "
                f"Get COI and paperwork ready. — Movd"
            )
            reminders_sent += 1
        
        elif move_date == target_dates["1_day"]:
            send_sms(
                mover_phone,
                f"Tomorrow's move: {customer_name}, {pickup_addr} → {dropoff_addr}. "
                f"Crew: {crew_names}. Arrive by {arrival_time}. — Movd"
            )
            reminders_sent += 1
        
        elif move_date == target_dates["day_of"]:
            send_sms(
                mover_phone,
                f"Today's move checklist: COI ✓ Paperwork ✓ Photos ✓ Signatures ✓ "
                f"Customer: {customer_name}. Good luck! — Movd"
            )
            reminders_sent += 1
    
    print(f"[MOVER_REMINDERS] Sent {reminders_sent} reminders across {len(all_jobs)} jobs")
    return {"statusCode": 200, "body": json.dumps({"reminders_sent": reminders_sent})}
