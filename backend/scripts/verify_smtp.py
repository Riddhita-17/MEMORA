"""Standalone diagnostic script to verify MEMORA SMTP and email configuration without exposing secrets."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parents[1]
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from app.config import load_settings
from app.db.models import User
from app.db.session import create_db_engine
from app.services.account_service import issue_email_verification_and_send
from app.services.email_service import OutboundEmail, build_email_service
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker


def mask_secret(val: str) -> str:
    if not val:
        return "(empty / not set)"
    return f"******** (configured, len={len(val)})"


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect and test MEMORA email/SMTP delivery path.")
    parser.add_argument("--send-to", help="Optionally send a real test email to this address", default=None)
    args = parser.parse_args()

    settings = load_settings()

    print("=" * 65)
    print("MEMORA EMAIL DELIVERY DIAGNOSTICS")
    print("=" * 65)
    print(f"Environment:                {settings.env}")
    print(f"Is Production:              {settings.is_production}")
    print(f"Require Verification:       {settings.require_email_verification}")
    print(f"Selected Email Mode:        {settings.email_mode}")
    print(f"Dev Outbox Directory:       {settings.email_dev_dir}")
    print(f"Email From Address:         {settings.email_from}")
    print(f"Frontend Base URL:          {settings.frontend_base_url}")
    print("-" * 65)
    print("SMTP CONFIGURATION:")
    print(f"  SMTP Host:                {settings.smtp_host or '(empty / not set)'}")
    print(f"  SMTP Port:                {settings.smtp_port}")
    print(f"  SMTP Username:            {settings.smtp_username or '(empty / not set)'}")
    print(f"  SMTP Password:            {mask_secret(settings.smtp_password)}")
    print(f"  SMTP Use TLS (STARTTLS):  {settings.smtp_use_tls}")
    print(f"  SMTP Use SSL:             {settings.smtp_use_ssl}")
    print("=" * 65)

    email_service = build_email_service(settings)
    provider_mode = email_service.provider.mode

    if provider_mode == "dev_outbox":
        print(f"\n[INFO] ACTIVE PROVIDER: DevOutboxEmailProvider")
        print(f"[EXPLANATION] All outgoing account verification emails are currently being")
        print(f"written as JSON files to local disk under:")
        print(f"  {settings.email_dev_dir}")
        print(f"No network packets are sent to Gmail or any mail server in this mode.")
        
        # Check outbox files
        outbox_dir = settings.email_dev_dir
        if outbox_dir.exists():
            files = sorted(outbox_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
            print(f"\nFound {len(files)} local email file(s) in dev outbox:")
            for f in files[:5]:
                print(f"  - {f.name} (modified: {f.stat().st_mtime})")
        else:
            print(f"\nDev outbox directory does not exist yet.")

    elif provider_mode == "smtp":
        print(f"\n[INFO] ACTIVE PROVIDER: SmtpEmailProvider")
        print(f"Attempting live connectivity & authentication test with {settings.smtp_host}:{settings.smtp_port}...")
        test_result = email_service.test_connection()
        if test_result.get("ok"):
            print(f"[SUCCESS] {test_result.get('message')}")
            if args.send_to:
                target_email = args.send_to.strip().lower()
                engine = create_db_engine(settings.database_path)
                SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
                
                with SessionLocal() as db:
                    matched_user = db.scalar(select(User).where(User.email == target_email))
                    if matched_user is not None and not bool(matched_user.email_verified):
                        print(f"\nTarget '{target_email}' matches unverified user (id={matched_user.id}).")
                        print("Issuing authentic single-use verification token in database...")
                        issue_email_verification_and_send(
                            db,
                            user=matched_user,
                            email_service=email_service,
                            settings=settings,
                        )
                        print(f"[SUCCESS] Authentic verification token issued and dispatched via {provider_mode}.")
                    elif matched_user is not None and bool(matched_user.email_verified):
                        print(f"\nTarget '{target_email}' matches ALREADY verified user (id={matched_user.id}).")
                        print("Sending SMTP test confirmation message (no bogus token attached)...")
                        msg = OutboundEmail(
                            to_email=target_email,
                            subject="MEMORA SMTP Delivery Test",
                            text_body=(
                                f"Hello {matched_user.name},\n\n"
                                "This is an automated SMTP verification test message from MEMORA.\n"
                                "Your email address is already verified on this platform.\n"
                                "No action is required.\n"
                            ),
                            category="diagnostic_test",
                        )
                        res = email_service._dispatch(msg, background=False)
                        print(f"[SUCCESS] SMTP confirmation email sent with message ID: {res}")
                    else:
                        print(f"\nTarget '{target_email}' is not a registered user.")
                        print("Sending diagnostic test notification (no bogus verification link)...")
                        msg = OutboundEmail(
                            to_email=target_email,
                            subject="MEMORA SMTP Delivery Test",
                            text_body=(
                                "Hello,\n\n"
                                "This is an automated SMTP verification test message from MEMORA.\n"
                                "This email confirms that the MEMORA SMTP configuration is successfully delivering emails.\n"
                                "No action is required.\n"
                            ),
                            category="diagnostic_test",
                        )
                        res = email_service._dispatch(msg, background=False)
                        print(f"[SUCCESS] SMTP diagnostic email sent with message ID: {res}")
        else:
            print(f"[ERROR] SMTP connection test failed: {test_result.get('error')}")

    email_service.dispose()
    print("=" * 65)


if __name__ == "__main__":
    main()
