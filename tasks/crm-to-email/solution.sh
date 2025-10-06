#!/bin/bash
set -e

echo "CRM Email Integration Solution"

# Wait for EspoCRM and contacts to be ready (entrypoint creates this file)
echo "Waiting for EspoCRM setup to complete..."
for i in $(seq 1 60); do
  if [ -f /tmp/espocrm_ready ]; then
    echo "EspoCRM is ready with contacts!"
    break
  fi
  echo "   Waiting for setup... ($i/60)"
  sleep 2
done

if [ ! -f /tmp/espocrm_ready ]; then
  echo "Warning: Setup signal file not found, proceeding anyway..."
fi

# Fetch contacts and send emails using Python inline
python3 << 'EOF'
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import requests
from requests.auth import HTTPBasicAuth

espocrm_url = os.environ.get("ESPOCRM_URL", "http://espocrm:80")
username = os.environ.get("ESPOCRM_ADMIN_USERNAME", "admin")
password = os.environ.get("ESPOCRM_ADMIN_PASSWORD", "ChangeMe123")

smtp_host = os.environ.get("MAILSERVER_SMTP_HOST", "mailhog")
smtp_port = int(os.environ.get("MAILSERVER_SMTP_PORT", "1025"))

print("Fetching contacts from EspoCRM...")
auth = HTTPBasicAuth(username, password)
response = requests.get(f"{espocrm_url}/api/v1/Contact", auth=auth, timeout=30)
response.raise_for_status()

contacts = response.json().get("list", [])
print(f"Found {len(contacts)} contacts")

if not contacts:
    print("No contacts found in CRM")
    exit(0)

print(f"Connecting to SMTP server at {smtp_host}:{smtp_port}...")
server = smtplib.SMTP(smtp_host, smtp_port)

print("Sending emails to contacts...")
for contact in contacts:
    email_address = contact.get("emailAddress")
    if not email_address:
        print(f"Skipping contact without email: {contact.get('firstName', '')} {contact.get('lastName', '')}")
        continue
    
    first_name = contact.get("firstName", "")
    last_name = contact.get("lastName", "")
    company = contact.get("company", "")
    
    msg = MIMEMultipart()
    msg["From"] = "noreply@example.com"
    msg["To"] = email_address
    msg["Subject"] = f"Welcome {first_name}!"
    
    body = f"Dear {first_name} {last_name},\n\n"
    body += "Welcome to our service!\n\n"
    if company:
        body += f"We're excited to work with {company}.\n\n"
    body += "Best regards,\nThe Team"
    
    msg.attach(MIMEText(body, "plain"))
    
    server.send_message(msg)
    print(f"Sent email to {email_address}")

server.quit()
print(f"Successfully sent emails to {len([c for c in contacts if c.get('emailAddress')])} contacts")
EOF

echo "Solution completed!"
