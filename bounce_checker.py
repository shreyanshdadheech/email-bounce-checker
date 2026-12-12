#!/usr/bin/env python3
"""
Email Bounce Checker Tool
Checks email addresses for bounces by sending test emails and tracking delivery status.
"""

import csv
import json
import smtplib
import socket
import time
import logging
import dns.resolver
import re
import imaplib
import email
from email.header import decode_header
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import List, Dict, Tuple, Set
import ssl
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import sys

class EmailBounceChecker:
    def __init__(self, config_file: str = "config.json"):
        """Initialize the bounce checker with configuration."""
        self.config = self.load_config(config_file)
        self.setup_logging()
        self.results = []
        self.processed_count = 0
        self.sent_count = {}
        self.total_daily_limit = self.calculate_total_daily_limit()
        self.sent_emails = {}  # Track sent emails for bounce detection
        self.bounced_emails = set()  # Track emails that bounced

    def load_config(self, config_file: str) -> Dict:
        """Load configuration from JSON file."""
        try:
            with open(config_file, 'r') as f:
                config = json.load(f)

            # Validate required fields
            if 'email_accounts' not in config:
                raise ValueError("email_accounts not found in config")
            if 'settings' not in config:
                raise ValueError("settings not found in config")

            return config
        except FileNotFoundError:
            print(f"Error: Config file '{config_file}' not found!")
            print("Please create a config.json file with your email credentials.")
            sys.exit(1)
        except json.JSONDecodeError as e:
            print(f"Error: Invalid JSON in config file: {e}")
            sys.exit(1)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)

    def setup_logging(self):
        """Setup logging configuration."""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('bounce_checker.log'),
                logging.StreamHandler(sys.stdout)
            ]
        )
        self.logger = logging.getLogger(__name__)

    def calculate_total_daily_limit(self) -> int:
        """Calculate total daily sending limit across all email accounts."""
        total = sum(account['daily_limit'] for account in self.config['email_accounts'])
        return total

    def validate_daily_limit(self, total_emails: int) -> bool:
        """Check if we have enough daily limit to process all emails."""
        if self.total_daily_limit < total_emails:
            print(f"\n❌ INSUFFICIENT DAILY LIMIT")
            print(f"Total emails to check: {total_emails}")
            print(f"Total daily limit available: {self.total_daily_limit}")
            print(f"You need at least {total_emails} daily limit to process all emails.")
            print(f"Current accounts provide {self.total_daily_limit} emails/day.")

            response = input("\nDo you want to continue with the available limit? (y/N): ").lower()
            return response == 'y'
        return True

    def get_smtp_config(self, email_account: Dict) -> Tuple[str, int]:
        """Get SMTP configuration based on email provider."""
        provider = email_account.get('provider', 'gmail').lower()

        smtp_configs = {
            'gmail': ('smtp.gmail.com', 587),
            'outlook': ('smtp-mail.outlook.com', 587),
            'yahoo': ('smtp.mail.yahoo.com', 587),
            'hotmail': ('smtp-mail.outlook.com', 587),
        }

        return smtp_configs.get(provider, smtp_configs['gmail'])

    def send_test_email(self, email_account: Dict, to_email: str) -> Dict:
        """Send a test email to check for bounce."""
        result = {
            'email': to_email,
            'status': 'unknown',
            'error': None,
            'account_used': email_account['email'],
            'timestamp': datetime.now().isoformat()
        }

        try:
            smtp_host, smtp_port = self.get_smtp_config(email_account)

            # Validate email format and DNS records first
            dns_valid, dns_msg = self.validate_email_dns(to_email)
            if not dns_valid:
                result['status'] = 'failed'
                result['error'] = dns_msg
                self.logger.warning(f"❌ DNS validation failed for {to_email}: {dns_msg}")
                return result

            self.logger.info(f"✅ DNS validation passed for {to_email}: {dns_msg}")

            # Create message
            msg = MIMEMultipart()
            msg['From'] = email_account['email']
            msg['To'] = to_email
            msg['Subject'] = self.config['settings']['bounce_check_email_subject']

            body = self.config['settings']['bounce_check_email_body']
            msg.attach(MIMEText(body, 'plain'))

            # Optional: Quick mailbox verification (may not work due to catch-all systems)
            # Note: This is often inaccurate due to DHA protection
            verification_result = self.verify_mailbox_exists(email_account, to_email)
            if not verification_result:
                self.logger.info(f"📝 Quick verification suggests mailbox doesn't exist, but will attempt sending anyway")

            # Send email with detailed error handling
            context = ssl.create_default_context()

            with smtplib.SMTP(smtp_host, smtp_port, timeout=self.config['settings']['timeout_seconds']) as server:
                server.starttls(context=context)
                server.login(email_account['email'], email_account['app_password'])

                # Try to send and get response
                response = server.send_message(msg)

                # Check response for any immediate rejections
                if response:
                    for recipient, status in response.items():
                        if recipient == to_email:
                            if status[0] >= 400:  # 4xx or 5xx status codes indicate failures
                                result['status'] = 'failed'
                                result['error'] = f"SMTP error {status[0]}: {status[1].decode() if isinstance(status[1], bytes) else status[1]}"
                                self.logger.warning(f"❌ SMTP rejection for {to_email}: {result['error']}")
                                return result

            result['status'] = 'sent'
            self.logger.info(f"✅ Email sent successfully to {to_email}")

            # Track sent email for bounce monitoring
            self.sent_emails[to_email.lower()] = {
                'sent_time': datetime.now(),
                'account_used': email_account['email'],
                'subject': self.config['settings']['bounce_check_email_subject']
            }

            # Update daily count for this account
            account_key = email_account['email']
            self.sent_count[account_key] = self.sent_count.get(account_key, 0) + 1

        except smtplib.SMTPRecipientsRefused as e:
            result['status'] = 'failed'
            result['error'] = f"Recipient refused: {e.recipients}"
            self.logger.warning(f"❌ Bounce detected for {to_email}: {e}")

        except smtplib.SMTPSenderRefused as e:
            result['status'] = 'failed'
            result['error'] = f"Sender refused: {e.sender}"
            self.logger.error(f"❌ Sender refused for {to_email}: {e}")

        except smtplib.SMTPDataError as e:
            result['status'] = 'failed'
            result['error'] = f"Data error: {e.smtp_error}"
            self.logger.error(f"❌ Data error for {to_email}: {e}")

        except smtplib.SMTPServerDisconnected:
            result['status'] = 'failed'
            result['error'] = "Server disconnected"
            self.logger.error(f"❌ Server disconnected while sending to {to_email}")

        except smtplib.SMTPHeloError:
            result['status'] = 'failed'
            result['error'] = "HELO/EHLO negotiation failed"
            self.logger.error(f"❌ HELO/EHLO negotiation failed for {to_email}")

        except smtplib.SMTPAuthenticationError as e:
            result['status'] = 'failed'
            result['error'] = f"Authentication failed: {e.smtp_error}"
            self.logger.error(f"❌ Authentication failed for {to_email}: {e}")

        except ConnectionRefusedError:
            result['status'] = 'failed'
            result['error'] = "Connection refused by server"
            self.logger.error(f"❌ Connection refused for {to_email}")

        except socket.timeout:
            result['status'] = 'failed'
            result['error'] = "Connection timeout"
            self.logger.error(f"❌ Connection timeout for {to_email}")

        except Exception as e:
            result['status'] = 'unknown'
            result['error'] = str(e)
            self.logger.error(f"❌ Error sending to {to_email}: {e}")

        return result

    def is_valid_email_format(self, email: str) -> bool:
        """Basic email format validation."""
        import re
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return bool(re.match(pattern, email))

    def validate_domain_exists(self, domain: str) -> Tuple[bool, str]:
        """Check if domain exists and has DNS records."""
        try:
            # Check for A record first (most common for domain existence)
            dns.resolver.resolve(domain, 'A')
            return True, f"Domain has A records"
        except dns.resolver.NXDOMAIN:
            return False, f"Domain does not exist"
        except dns.resolver.NoAnswer:
            try:
                # Try CNAME record
                dns.resolver.resolve(domain, 'CNAME')
                return True, f"Domain has CNAME records"
            except dns.resolver.NoAnswer:
                try:
                    # Try MX record (some domains only have MX)
                    dns.resolver.resolve(domain, 'MX')
                    return True, f"Domain has MX records"
                except dns.resolver.NoAnswer:
                    return False, f"Domain has no A, CNAME, or MX records"
        except Exception as e:
            return False, f"DNS lookup failed: {str(e)}"

    def validate_mx_records(self, domain: str) -> Tuple[bool, str]:
        """Check if domain has valid MX records for email."""
        try:
            mx_records = dns.resolver.resolve(domain, 'MX')
            if len(mx_records) > 0:
                mx_hosts = [str(mx.exchange).rstrip('.') for mx in mx_records]
                return True, f"Domain has {len(mx_records)} MX records: {', '.join(mx_hosts)}"
            else:
                return False, f"Domain has no MX records"
        except dns.resolver.NoAnswer:
            # Try A record as fallback (some domains accept email without MX)
            try:
                a_records = dns.resolver.resolve(domain, 'A')
                if len(a_records) > 0:
                    return True, f"Domain has A records (no MX but may accept email)"
                else:
                    return False, f"Domain has no A records and no MX records"
            except:
                return False, f"Domain has no MX records and no A records"
        except dns.resolver.NXDOMAIN:
            return False, f"Domain does not exist"
        except Exception as e:
            return False, f"MX lookup failed: {str(e)}"

    def validate_email_dns(self, email: str) -> Tuple[bool, str]:
        """Validate email format and DNS records."""
        # Check format first
        if not self.is_valid_email_format(email):
            return False, "Invalid email format"

        # Extract domain
        domain = email.split('@')[1].lower()

        # Check if domain exists
        domain_valid, domain_msg = self.validate_domain_exists(domain)
        if not domain_valid:
            return False, f"Domain validation failed: {domain_msg}"

        # Check MX records
        mx_valid, mx_msg = self.validate_mx_records(domain)
        if not mx_valid:
            return False, f"MX validation failed: {mx_msg}"

        return True, f"Email passed all DNS validations: {mx_msg}"

    def verify_mailbox_exists(self, email_account: Dict, to_email: str) -> bool:
        """Verify if mailbox exists by testing RCPT TO command without sending email."""
        try:
            smtp_host, smtp_port = self.get_smtp_config(email_account)

            with smtplib.SMTP(smtp_host, smtp_port, timeout=self.config['settings']['timeout_seconds']) as server:
                server.starttls()
                server.login(email_account['email'], email_account['app_password'])

                # Set the sender ( MAIL FROM command )
                server.mail(email_account['email'])

                # Try to set the recipient ( RCPT TO command ) - this tests if mailbox exists
                code, message = server.rcpt(to_email)

                if code == 250:
                    # 250 = OK, mailbox exists
                    self.logger.info(f"✅ Mailbox exists: {to_email}")
                    return True
                elif code in [550, 551, 553]:
                    # 550 = Requested action not taken: mailbox unavailable
                    # 551 = User not local; please try <forward-path>
                    # 553 = Requested action not taken: mailbox name not allowed
                    self.logger.warning(f"❌ Mailbox does not exist: {to_email} (Code: {code})")
                    return False
                else:
                    # Other codes might be temporary issues or greylisting
                    self.logger.warning(f"⚠️ Ambiguous mailbox status for {to_email}: Code {code}, {message}")
                    # For ambiguous cases, we'll assume it might exist and let the actual send determine
                    return True

        except smtplib.SMTPRecipientsRefused as e:
            # This means the recipient was refused
            if to_email in e.recipients:
                self.logger.warning(f"❌ SMTP refused recipient: {to_email}")
                return False
            else:
                self.logger.warning(f"⚠️ Unexpected SMTP refusal for {to_email}: {e}")
                return True
        except Exception as e:
            # If verification fails due to network issues, assume it might exist
            self.logger.warning(f"⚠️ Mailbox verification failed for {to_email}: {e} - assuming it exists")
            return True

    def process_email_batch(self, email_batch: List[str], account: Dict) -> List[Dict]:
        """Process a batch of emails with a single account."""
        batch_results = []

        for email in email_batch:
            # Check if account has reached daily limit
            daily_sent = self.sent_count.get(account['email'], 0)
            if daily_sent >= account['daily_limit']:
                self.logger.warning(f"⚠️ Daily limit reached for account {account['email']}")
                break

            result = self.send_test_email(account, email)
            batch_results.append(result)

            # Update progress
            self.processed_count += 1
            progress = (self.processed_count / len(self.results)) * 100
            print(f"\rProgress: {self.processed_count}/{len(self.results)} ({progress:.1f}%) - "
                  f"Status: {result['status']} - Email: {email[:30]}...", end='', flush=True)

            # Small delay to avoid overwhelming the server
            time.sleep(0.1)

        return batch_results

    def load_emails_from_csv(self, csv_file: str) -> List[str]:
        """Load email addresses from CSV file."""
        emails = []
        try:
            with open(csv_file, 'r', newline='', encoding='utf-8-sig') as file:
                reader = csv.DictReader(file)
                if 'Email' not in reader.fieldnames:
                    print("Error: CSV file must have an 'Email' column")
                    sys.exit(1)

                for row in reader:
                    email = row['Email'].strip()
                    if email:
                        emails.append(email)

            self.logger.info(f"Loaded {len(emails)} emails from {csv_file}")
            return emails

        except FileNotFoundError:
            print(f"Error: CSV file '{csv_file}' not found!")
            sys.exit(1)
        except Exception as e:
            print(f"Error reading CSV file: {e}")
            sys.exit(1)

    def distribute_emails_across_accounts(self, emails: List[str]) -> Dict[str, List[str]]:
        """Distribute emails across available accounts based on daily limits."""
        distribution = {}
        remaining_emails = emails.copy()

        for account in self.config['email_accounts']:
            account_limit = account['daily_limit']
            emails_for_account = remaining_emails[:account_limit]
            distribution[account['email']] = emails_for_account
            remaining_emails = remaining_emails[account_limit:]

            if not remaining_emails:
                break

        return distribution

    def process_emails(self, emails: List[str]) -> List[Dict]:
        """Process all emails and check for bounces."""
        self.logger.info(f"Starting bounce check for {len(emails)} emails")
        self.results = [{'email': email, 'status': 'pending'} for email in emails]

        # Distribute emails across accounts
        distribution = self.distribute_emails_across_accounts(emails)

        print(f"\n📧 Email Distribution:")
        for account_email, assigned_emails in distribution.items():
            print(f"  {account_email}: {len(assigned_emails)} emails")

        all_results = []

        # Process emails for each account
        for account_email, assigned_emails in distribution.items():
            if not assigned_emails:
                continue

            account = next(acc for acc in self.config['email_accounts'] if acc['email'] == account_email)
            print(f"\n🔄 Processing emails with account: {account_email}")

            batch_results = self.process_email_batch(assigned_emails, account)
            all_results.extend(batch_results)

        print(f"\n\n✅ Processing completed!")
        return all_results

    def save_results(self, results: List[Dict], output_file: str = "bounce_check_results.csv"):
        """Save results to CSV file."""
        # Separate results by status
        sent_emails = [r for r in results if r['status'] == 'sent']
        failed_emails = [r for r in results if r['status'] == 'failed']
        unknown_emails = [r for r in results if r['status'] == 'unknown']

        # Save main results
        with open(output_file, 'w', newline='', encoding='utf-8') as file:
            fieldnames = ['email', 'status', 'error', 'account_used', 'timestamp']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(results)

        # Save valid emails (sent successfully)
        valid_emails_file = "valid_emails.csv"
        with open(valid_emails_file, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(['Email'])
            for result in sent_emails:
                writer.writerow([result['email']])

        # Print summary
        print(f"\n📊 RESULTS SUMMARY:")
        print(f"  ✅ Sent (Valid): {len(sent_emails)}")
        print(f"  ❌ Failed (Bounced): {len(failed_emails)}")
        print(f"  ❓ Unknown: {len(unknown_emails)}")
        print(f"  📄 Total processed: {len(results)}")
        print(f"\n📁 Files created:")
        print(f"  • {output_file} - Full results with status")
        print(f"  • {valid_emails_file} - Valid emails only")

        self.logger.info(f"Results saved to {output_file}")
        self.logger.info(f"Valid emails saved to {valid_emails_file}")

    def get_imap_config(self, email_account: Dict) -> Tuple[str, int]:
        """Get IMAP configuration based on email provider."""
        provider = email_account.get('provider', 'gmail').lower()

        imap_configs = {
            'gmail': ('imap.gmail.com', 993),
            'outlook': ('outlook.office365.com', 993),
            'yahoo': ('imap.mail.yahoo.com', 993),
            'hotmail': ('outlook.office365.com', 993),
        }

        return imap_configs.get(provider, imap_configs['gmail'])

    def check_for_bounces(self, wait_time: int = 60) -> None:
        """Check email accounts for bounce notifications after sending."""
        if not self.sent_emails:
            return

        self.logger.info(f"📧 Waiting {wait_time} seconds for bounce notifications...")
        time.sleep(wait_time)

        self.logger.info("🔍 Checking for bounce notifications...")
        bounces_found = 0

        for account in self.config['email_accounts']:
            try:
                account_bounces = self.check_account_bounces(account)
                bounces_found += account_bounces
            except Exception as e:
                self.logger.error(f"Error checking bounces for {account['email']}: {e}")

        if bounces_found > 0:
            self.logger.info(f"📊 Found {bounces_found} bounce notifications")
            self.update_results_with_bounces()
            self.save_updated_results()

    def check_account_bounces(self, email_account: Dict) -> int:
        """Check a single email account for bounce notifications."""
        try:
            imap_host, imap_port = self.get_imap_config(email_account)

            with imaplib.IMAP4_SSL(imap_host, imap_port) as imap:
                imap.login(email_account['email'], email_account['app_password'])
                imap.select('inbox')

                # Search for recent bounce emails
                since_date = (datetime.now() - timedelta(hours=1)).strftime("%d-%b-%Y")
                search_criteria = f'(UNSEEN FROM "mailer-daemon" SINCE {since_date})'
                status, messages = imap.search(None, search_criteria)

                if status != 'OK' or not messages[0]:
                    return 0

                email_ids = messages[0].split()
                bounce_count = 0

                for email_id in email_ids:
                    try:
                        status, msg_data = imap.fetch(email_id, '(RFC822)')
                        if status == 'OK':
                            raw_email = msg_data[0][1]
                            bounce_info = self.parse_bounce_email(raw_email)
                            if bounce_info:
                                self.bounced_emails.add(bounce_info['bounced_email'].lower())
                                bounce_count += 1
                                self.logger.info(f"📨 Found bounce for: {bounce_info['bounced_email']} - {bounce_info['reason']}")

                    except Exception as e:
                        self.logger.error(f"Error parsing email {email_id}: {e}")

                return bounce_count

        except Exception as e:
            self.logger.error(f"Error connecting to IMAP for {email_account['email']}: {e}")
            return 0

    def parse_bounce_email(self, raw_email: bytes) -> Dict:
        """Parse a bounce email to extract the bounced email address and reason."""
        try:
            msg = email.message_from_bytes(raw_email)
            subject = self.decode_header_value(msg.get('Subject', ''))
            from_addr = msg.get('From', '')

            # Common bounce patterns
            bounce_patterns = [
                r'[\s\[]([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})[\s\]]',
                r'Recipient:\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})',
                r'to:\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})',
                r'failed\s*for\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})',
                r'User\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\s*unknown',
            ]

            # Extract email body
            body = self.extract_email_body(msg)

            # Search for bounced email in subject and body
            text_to_search = f"{subject} {body} {from_addr}".lower()

            for pattern in bounce_patterns:
                matches = re.search(pattern, text_to_search, re.IGNORECASE)
                if matches:
                    bounced_email = matches.group(1).strip().lower()

                    # Check if this is one of our sent emails
                    if bounced_email in self.sent_emails:
                        reason = self.extract_bounce_reason(subject, body)
                        return {
                            'bounced_email': bounced_email,
                            'reason': reason,
                            'subject': subject,
                            'from': from_addr
                        }

        except Exception as e:
            self.logger.error(f"Error parsing bounce email: {e}")

        return None

    def extract_email_body(self, msg) -> str:
        """Extract text body from email message."""
        body = ""
        if msg.is_multipart():
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    try:
                        body += part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    except:
                        pass
        else:
            try:
                body = msg.get_payload(decode=True).decode('utf-8', errors='ignore')
            except:
                body = str(msg.get_payload())

        return body

    def extract_bounce_reason(self, subject: str, body: str) -> str:
        """Extract bounce reason from subject and body."""
        text = f"{subject} {body}".lower()

        bounce_reasons = {
            'address not found': 'Mailbox does not exist',
            'user unknown': 'User account does not exist',
            'recipient not found': 'Recipient not found',
            'invalid recipient': 'Invalid email address',
            'mailbox unavailable': 'Mailbox unavailable',
            'permanent failure': 'Permanent delivery failure',
            '550': 'SMTP 550 error (mailbox not found)',
            '551': 'SMTP 551 error (user not local)',
            '553': 'SMTP 553 error (mailbox name not allowed)',
        }

        for pattern, reason in bounce_reasons.items():
            if pattern in text:
                return reason

        return 'Email delivery failed'

    def decode_header_value(self, header_value: str) -> str:
        """Decode email header value."""
        try:
            decoded_parts = decode_header(header_value)
            decoded = []
            for part, encoding in decoded_parts:
                if isinstance(part, bytes):
                    decoded.append(part.decode(encoding or 'utf-8', errors='ignore'))
                else:
                    decoded.append(part)
            return ''.join(decoded)
        except:
            return header_value

    def update_results_with_bounces(self) -> None:
        """Update the results to mark bounced emails as failed."""
        for result in self.results:
            if result['email'].lower() in self.bounced_emails and result['status'] == 'sent':
                result['status'] = 'failed'
                result['error'] = 'Mailbox does not exist (bounce notification received)'
                self.logger.info(f"🔄 Updated {result['email']} status: sent -> failed (bounced)")

    def save_updated_results(self) -> None:
        """Save updated results after bounce detection."""
        # Separate results by status
        sent_emails = [r for r in self.results if r['status'] == 'sent']
        failed_emails = [r for r in self.results if r['status'] == 'failed']
        unknown_emails = [r for r in self.results if r['status'] == 'unknown']

        # Save updated main results
        output_file = "bounce_check_results_updated.csv"
        with open(output_file, 'w', newline='', encoding='utf-8') as file:
            fieldnames = ['email', 'status', 'error', 'account_used', 'timestamp']
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.results)

        # Save updated valid emails
        valid_emails_file = "valid_emails_updated.csv"
        with open(valid_emails_file, 'w', newline='', encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(['Email'])
            for result in sent_emails:
                writer.writerow([result['email']])

        # Print updated summary
        print(f"\n🔄 UPDATED RESULTS AFTER BOUNCE DETECTION:")
        print(f"  ✅ Sent (Valid): {len(sent_emails)}")
        print(f"  ❌ Failed (Bounced): {len(failed_emails)}")
        print(f"  ❓ Unknown: {len(unknown_emails)}")
        print(f"  📄 Total processed: {len(self.results)}")
        print(f"  📨 Bounces detected: {len(self.bounced_emails)}")
        print(f"\n📁 Updated files created:")
        print(f"  • {output_file} - Updated results with bounce detection")
        print(f"  • {valid_emails_file} - Updated valid emails only")

    def run(self, csv_file: str):
        """Run the bounce checker."""
        print("🚀 Starting Email Bounce Checker")
        print("=" * 50)

        # Load emails
        emails = self.load_emails_from_csv(csv_file)

        # Validate daily limit
        if not self.validate_daily_limit(len(emails)):
            print("Operation cancelled.")
            return

        print(f"\n✅ Daily limit validated: {self.total_daily_limit} available for {len(emails)} emails")

        # Process emails
        results = self.process_emails(emails)

        # Save initial results
        self.save_results(results)

        # Check for bounce notifications
        if results and any(r['status'] == 'sent' for r in results):
            print("\n📧 Monitoring for bounce notifications...")
            self.check_for_bounces(wait_time=120)  # Wait 2 minutes for bounces

        print("\n🎉 Complete bounce check finished!")


def main():
    """Main function to run the bounce checker."""
    if len(sys.argv) != 2:
        print("Usage: python bounce_checker.py <csv_file>")
        print("Example: python bounce_checker.py emails.csv")
        sys.exit(1)

    csv_file = sys.argv[1]

    if not os.path.exists(csv_file):
        print(f"Error: File '{csv_file}' not found!")
        sys.exit(1)

    # Create checker and run
    checker = EmailBounceChecker()
    checker.run(csv_file)


if __name__ == "__main__":
    main()