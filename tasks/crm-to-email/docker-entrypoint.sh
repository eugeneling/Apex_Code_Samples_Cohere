#!/bin/bash
set -e

echo "Starting CRM-to-Email task with pre-populated contacts"

# Wait for EspoCRM to be ready
echo "Waiting for EspoCRM to be ready..."
for i in $(seq 1 60); do
  if curl -s http://espocrm:80 > /dev/null 2>&1; then
    echo "EspoCRM is ready!"
    break
  fi
  echo "   EspoCRM not ready, waiting... ($i/60)"
  sleep 5
done

# Wait for EspoCRM to fully initialize
echo "Waiting for EspoCRM to fully initialize..."
sleep 30

# Get authentication token from EspoCRM
echo "Authenticating with EspoCRM..."
AUTH_RESPONSE=$(curl -s -X GET "http://espocrm:80/api/v1/App/user" \
  -H "Espo-Authorization: $(printf "%s:%s" "admin" "ChangeMe123" | base64)" \
  -H "Content-Type: application/json")

if echo "$AUTH_RESPONSE" | grep -q "token"; then
  TOKEN=$(echo "$AUTH_RESPONSE" | jq -r '.token')
  echo "Successfully authenticated with EspoCRM"
else
  echo "Failed to authenticate with EspoCRM"
  echo "Response: $AUTH_RESPONSE"
  exit 1
fi

# Create contacts in EspoCRM using the API
echo "Creating sample contacts in EspoCRM..."

# Sample contacts data
CONTACTS=(
  '{"firstName":"John","lastName":"Doe","emailAddress":"john.doe@example.com","phoneNumber":"+1-555-0123","company":"Acme Corp"}'
  '{"firstName":"Jane","lastName":"Smith","emailAddress":"jane.smith@example.com","phoneNumber":"+1-555-0124","company":"Tech Solutions Inc"}'
  '{"firstName":"Bob","lastName":"Johnson","emailAddress":"bob.johnson@example.com","phoneNumber":"+1-555-0125","company":"Global Enterprises"}'
  '{"firstName":"Alice","lastName":"Williams","emailAddress":"alice.williams@example.com","phoneNumber":"+1-555-0126","company":"Innovation Labs"}'
  '{"firstName":"Charlie","lastName":"Brown","emailAddress":"charlie.brown@example.com","phoneNumber":"+1-555-0127","company":"Digital Dynamics"}'
  '{"firstName":"David","lastName":"Miller","emailAddress":"david.miller@example.com","phoneNumber":"+1-555-0128","company":"Future Systems"}'
  '{"firstName":"Emma","lastName":"Davis","emailAddress":"emma.davis@example.com","phoneNumber":"+1-555-0129","company":"Cloud Technologies"}'
  '{"firstName":"Michael","lastName":"Wilson","emailAddress":"michael.wilson@example.com","phoneNumber":"+1-555-0130","company":"Data Solutions"}'
  '{"firstName":"Sarah","lastName":"Moore","emailAddress":"sarah.moore@example.com","phoneNumber":"+1-555-0131","company":"AI Innovations"}'
  '{"firstName":"James","lastName":"Taylor","emailAddress":"james.taylor@example.com","phoneNumber":"+1-555-0132","company":"Smart Systems"}'
)

# Create each contact
CREATED_COUNT=0
for contact_data in "${CONTACTS[@]}"; do
  echo "Creating contact: $(echo "$contact_data" | jq -r '.firstName + " " + .lastName')"
  
  RESPONSE=$(curl -s -X POST "http://espocrm:80/api/v1/Contact" \
    -H "Espo-Authorization: $(printf "%s:%s" "admin" "$TOKEN" | base64)" \
    -H "Content-Type: application/json" \
    -H "X-Skip-Duplicate-Check: true" \
    -d "$contact_data")
  
  if echo "$RESPONSE" | grep -q "id"; then
    echo "Contact created successfully"
    CREATED_COUNT=$((CREATED_COUNT + 1))
  else
    echo "Failed to create contact: $RESPONSE"
  fi
done

echo "EspoCRM setup complete!"
echo "Created $CREATED_COUNT contacts in EspoCRM"

# Verify contacts were created
echo "Verifying contacts in EspoCRM..."
VERIFY_RESPONSE=$(curl -s -X GET "http://espocrm:80/api/v1/Contact?maxSize=20" \
  -H "Espo-Authorization: $(printf "%s:%s" "admin" "$TOKEN" | base64)" \
  -H "X-No-Total: true")

CONTACT_COUNT=$(echo "$VERIFY_RESPONSE" | jq -r '.list | length')
echo "Found $CONTACT_COUNT contacts in EspoCRM"

# Wait for MailHog SMTP to be ready
echo "Waiting for MailHog SMTP to be ready..."
for i in $(seq 1 60); do
  if nc -z mailhog 1025 2>/dev/null; then
    echo "MailHog SMTP is ready on port 1025!"
    sleep 2
    echo "MailHog is ready to receive emails"
    break
  fi
  echo "   MailHog SMTP not ready, waiting... ($i/60)"
  sleep 2
done

# Check if MailHog is ready
if ! nc -z mailhog 1025 2>/dev/null; then
  echo "Warning: MailHog SMTP may not be fully ready"
fi

# Create signal file to indicate setup is complete
touch /tmp/espocrm_ready

echo "CRM-to-Email task environment initialization completed!"
echo "Ready for email integration testing..."

# Keep container running
exec "$@"