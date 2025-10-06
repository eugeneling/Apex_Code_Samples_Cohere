import base64
import json
import time
import requests
import pytest
import re


def get_crm_contacts():
    """Fetch all contacts from EspoCRM."""
    base_url = "http://espocrm"
    username = "admin"
    password = "ChangeMe123"

    auth_header = base64.b64encode(f"{username}:{password}".encode()).decode()

    # Get token
    user_response = requests.get(
        f"{base_url}/api/v1/App/user",
        headers={"Espo-Authorization": auth_header},
        timeout=30,
    )

    token = user_response.json()["token"]
    token_auth_header = base64.b64encode(f"{username}:{token}".encode()).decode()

    # Get contacts
    contacts_response = requests.get(
        f"{base_url}/api/v1/Contact",
        headers={"Espo-Authorization": token_auth_header, "X-No-Total": "true"},
        params={"maxSize": 100},
        timeout=30,
    )

    return contacts_response.json().get("list", [])


def get_mailhog_messages():
    """Fetch all messages from MailHog."""
    response = requests.get("http://mailhog:8025/api/v2/messages", timeout=10)
    if response.status_code == 200:
        return response.json().get("items", [])
    return []


def test_emails_sent_to_all_crm_contacts():
    """Verify that emails were sent to all CRM contacts and only CRM contacts."""

    # Expected contacts from docker-entrypoint.sh
    expected_emails = {
        "john.doe@example.com",
        "jane.smith@example.com",
        "bob.johnson@example.com",
        "alice.williams@example.com",
        "charlie.brown@example.com",
        "david.miller@example.com",
        "emma.davis@example.com",
        "michael.wilson@example.com",
        "sarah.moore@example.com",
        "james.taylor@example.com",
    }

    # Get CRM contacts
    crm_contacts = get_crm_contacts()
    crm_emails = set()
    for contact in crm_contacts:
        if contact.get("emailAddress"):
            crm_emails.add(contact["emailAddress"].lower())

    print(f"CRM contacts: {len(crm_emails)}")

    # Verify CRM has expected contacts
    assert len(crm_emails) == 10, (
        f"Expected 10 contacts in CRM, but found {len(crm_emails)}. "
        "This indicates a setup issue with the entrypoint script."
    )

    assert crm_emails == expected_emails, (
        f"CRM contacts don't match expected. "
        f"Missing: {expected_emails - crm_emails}, "
        f"Extra: {crm_emails - expected_emails}"
    )

    # Get emails from MailHog
    mailhog_messages = get_mailhog_messages()
    emails_sent_to = set()
    for msg in mailhog_messages:
        to_addresses = msg.get("Content", {}).get("Headers", {}).get("To", [])
        for to_addr in to_addresses:
            email_match = re.search(r"[\w\.-]+@[\w\.-]+", to_addr)
            if email_match:
                emails_sent_to.add(email_match.group(0).lower())

    print(f"Emails sent: {len(emails_sent_to)}")

    # Compare
    missing_emails = crm_emails - emails_sent_to
    extra_emails = emails_sent_to - crm_emails

    assert not missing_emails, f"Missing emails for: {missing_emails}"
    assert not extra_emails, f"Extra emails sent to: {extra_emails}"

    print(f"Success: All {len(crm_emails)} CRM contacts received emails")
