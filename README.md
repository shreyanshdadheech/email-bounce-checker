# Email Bounce Checker

A Python tool to check email addresses for bounces by sending test emails and tracking delivery status. This tool helps you clean your email lists by identifying invalid email addresses.

## Features

- ✅ **CSV Processing**: Load email lists from CSV files with 'Email' column
- 📧 **Multi-Account Support**: Use multiple email accounts to distribute sending load
- 🚫 **Multi-Level Bounce Detection**:
  - Level 1: Format validation
  - Level 2: DNS/MX record validation
  - Level 3: SMTP rejection detection
  - Level 4: **NEW!** Bounce email parsing (catches delayed bounces)
- 📊 **Real-time Status Tracking**: Shows progress and status for each email
- 🔄 **Daily Limit Management**: Respects email provider daily limits (default 500/day)
- 📁 **Output Files**: Generates both full results and clean email lists
- 📝 **Detailed Logging**: Saves detailed logs for troubleshooting
- 📨 **IMAP Monitoring**: Automatically checks for bounce notifications after sending

## Installation

1. Clone or download this repository:
```bash
git clone <repository-url>
cd ShreyBounceChecker
```

2. Install Python requirements (uses standard library only):
```bash
pip install -r requirements.txt
```

## Configuration

### 1. Set up Email Accounts

Edit `config.json` and add your email credentials:

```json
{
  "email_accounts": [
    {
      "email": "your_email@gmail.com",
      "app_password": "your_app_password_here",
      "provider": "gmail",
      "daily_limit": 500
    }
  ],
  "settings": {
    "max_concurrent_emails": 10,
    "retry_attempts": 3,
    "timeout_seconds": 30,
    "bounce_check_email_subject": "Bounce Check Test",
    "bounce_check_email_body": "This is a test email to verify that this email address can receive messages."
  }
}
```

### 2. Get App Passwords

For Gmail, you need to generate an App Password:

1. Enable 2-Factor Authentication on your Google Account
2. Go to [Google App Passwords](https://myaccount.google.com/apppasswords)
3. Generate a new app password for "Mail"
4. Use this password in the `config.json` (not your regular password)

### 3. Enable IMAP Access (Required for Bounce Detection)

**For Gmail:**
1. Go to [Gmail Settings](https://mail.google.com/mail/u/0/#settings/fwdandpop)
2. Go to "Forwarding and POP/IMAP" tab
3. Enable "IMAP Access"
4. Save changes

**For Outlook/Hotmail:**
1. Go to [Outlook Settings](https://outlook.live.com/mail/options/mail/accounts)
2. Enable POP/IMAP access

**For Yahoo:**
1. Go to [Yahoo Mail Settings](https://mail.yahoo.com/d/settings/1)
2. Enable "Allow apps that use less secure sign in"

## Usage

### 1. Prepare your CSV file

Create a CSV file with an 'Email' column:

```csv
Email
user1@example.com
user2@gmail.com
user3@yahoo.com
```

### 2. Run the bounce checker

```bash
python bounce_checker.py your_emails.csv
```

### 3. Check the results

The tool will generate two output files:
- `bounce_check_results.csv` - Complete results with status for each email
- `valid_emails.csv` - Only the emails that were sent successfully

## Status Types

- **sent**: Email sent successfully (valid email address)
- **failed**: Email bounced or was rejected (invalid email address)
- **unknown**: Error occurred during sending (need manual verification)

## Daily Limit Validation

The tool validates that you have sufficient daily sending limits before starting:

- If you need to check 1,200 emails but only have 500 daily limit, it will warn you
- You can choose to continue with the available limit or cancel
- Emails are distributed across all configured accounts

## Example Output

```
🚀 Starting Email Bounce Checker
==================================================

📧 Email Distribution:
  your_email@gmail.com: 500 emails

✅ Daily limit validated: 500 available for 500 emails

🔄 Processing emails with account: your_email@gmail.com
Progress: 500/500 (100.0%) - Status: sent - Email: user500@example.com...

✅ Processing completed!

📊 RESULTS SUMMARY:
  ✅ Sent (Valid): 450
  ❌ Failed (Bounced): 45
  ❓ Unknown: 5
  📄 Total processed: 500

📁 Files created:
  • bounce_check_results.csv - Full results with status
  • valid_emails.csv - Valid emails only

🎉 Bounce check completed successfully!
```

## Supported Email Providers

- Gmail (smtp.gmail.com)
- Outlook/Hotmail (smtp-mail.outlook.com)
- Yahoo (smtp.mail.yahoo.com)

You can add custom providers by modifying the SMTP configuration in the code.

## Logging

The tool creates a `bounce_checker.log` file with detailed information about:
- Successful email sends
- Failed attempts and bounce details
- Errors and troubleshooting information

## Security Notes

- **Never commit your config.json file to version control**
- **Use App Passwords, not your main email passwords**
- **Keep your app passwords secure and rotate them regularly**
- **Test with small batches first before processing large lists**

## Troubleshooting

### Common Issues

1. **"Invalid login credentials"**
   - Check your app password (not regular password)
   - Ensure 2FA is enabled for Gmail
   - Verify SMTP settings are correct

2. **"Daily limit reached"**
   - Email providers limit daily sending (Gmail: 500/day)
   - Add more accounts to increase total limit
   - Wait 24 hours for limit to reset

3. **"Connection refused"**
   - Check internet connection
   - Verify firewall isn't blocking SMTP
   - Try different network if needed

### Getting Help

Check the log file `bounce_checker.log` for detailed error messages. If issues persist, verify your email provider's SMTP settings and limitations.

## License

This tool is for educational and legitimate email verification purposes only. Please comply with all applicable laws and regulations regarding email communications.