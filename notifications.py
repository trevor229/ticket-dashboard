"""Notification senders for Ticket Dashboard (Email + Discord)."""

import aiosmtplib
import httpx
from email.message import EmailMessage
from typing import Optional


class EmailNotifier:
    """Send HTML email notifications via Gmail SMTP."""
    
    def __init__(
        self,
        smtp_host: str,
        smtp_port: int,
        username: str,
        password: str,
        recipient: str,
        ticket_url_template: str = "",
    ):
        self.smtp_host = smtp_host
        self.smtp_port = smtp_port
        self.username = username
        self.password = password
        self.recipient = recipient
        self.ticket_url_template = ticket_url_template
    
    def _ticket_url(self, ticket_number: str) -> str:
        """Build ticket URL from template."""
        if not self.ticket_url_template:
            return ""
        return self.ticket_url_template.replace("###", ticket_number)
    
    def build_email_html(self, tickets: list[dict], area_name: str) -> str:
        """Build HTML email body with ticket table."""
        rows_html = ""
        
        for ticket in tickets:
            raw = ticket.get("raw_data", {})
            ticket_num = ticket.get("ticket_number", "Unknown")
            ticket_type = ticket.get("ticket_type", "Unknown").capitalize()
            status = ticket.get("status", "Unknown")
            address = ticket.get("address", "")
            city = ticket.get("city", "")
            county = ticket.get("county", "")
            
            # Format age
            released_at = ticket.get("released_at")
            age_str = self._format_age(released_at) if released_at else "Unknown"
            
            # Build ticket link
            url = self._ticket_url(ticket_num)
            if url:
                ticket_cell = f'<a href="{url}" style="color: #3B82F6; text-decoration: none;">{ticket_num}</a>'
            else:
                ticket_cell = ticket_num
            
            rows_html += f"""
                <tr>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{ticket_cell}</td>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{ticket_type}</td>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{status}</td>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{address}, {city}</td>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{county}</td>
                    <td style="padding: 8px; border-bottom: 1px solid #ddd;">{age_str}</td>
                </tr>
            """
        
        html = f"""
<!DOCTYPE html>
<html>
<head>
    <style>
        body {{ font-family: Arial, sans-serif; color: #333; }}
        .container {{ max-width: 800px; margin: 0 auto; padding: 20px; }}
        h1 {{ color: #1f2937; font-size: 24px; }}
        h2 {{ color: #4b5563; font-size: 18px; margin-top: 0; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
        th {{ background-color: #f3f4f6; padding: 10px; text-align: left; font-weight: bold; border-bottom: 2px solid #d1d5db; }}
        td {{ font-size: 14px; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>811 Ticket Dashboard Notification</h1>
        <h2>Area: {area_name}</h2>
        <p><strong>{len(tickets)} ticket(s) found</strong> in the notification area during the daily poll.</p>
        
        <table>
            <thead>
                <tr>
                    <th>Ticket #</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Address</th>
                    <th>County</th>
                    <th>Age</th>
                </tr>
            </thead>
            <tbody>
                {rows_html}
            </tbody>
        </table>
    </div>
</body>
</html>
        """
        
        return html
    
    def _format_age(self, released_at_str: str) -> str:
        """Format age as human readable (e.g., '2h 15m', '3d 4h')."""
        from datetime import datetime
        
        try:
            released = datetime.fromisoformat(released_at_str.replace("Z", "+00:00"))
            now = datetime.now(released.tzinfo)
            delta = now - released
            
            days = delta.days
            hours = delta.seconds // 3600
            minutes = (delta.seconds % 3600) // 60
            
            if days > 0:
                return f"{days}d {hours}h"
            elif hours > 0:
                return f"{hours}h {minutes}m"
            else:
                return f"{minutes}m"
        except Exception:
            return "Unknown"
    
    async def send(self, tickets: list[dict], area_name: str) -> bool:
        """Send email notification. Returns True on success."""
        html_body = self.build_email_html(tickets, area_name)
        
        message = EmailMessage()
        message["From"] = self.username
        message["To"] = self.recipient
        message["Subject"] = f"811 Tickets: {len(tickets)} found in {area_name}"
        message.set_content(f"{len(tickets)} ticket(s) found in notification area '{area_name}'.")
        message.add_alternative(html_body, subtype="html")
        
        try:
            await aiosmtplib.send(
                message,
                hostname=self.smtp_host,
                port=self.smtp_port,
                username=self.username,
                password=self.password,
                start_tls=True,
                timeout=30,
            )
            return True
        except Exception as e:
            import traceback
            print(f"Email send failed: {e}")
            traceback.print_exc()
            return False


class DiscordNotifier:
    """Send Discord webhook notifications with rich embeds."""
    
    def __init__(self, webhook_url: str, ticket_url_template: str = "", webpage_url: str = ""):
        self.webhook_url = webhook_url
        self.ticket_url_template = ticket_url_template
        self.webpage_url = webpage_url
    
    def _ticket_url(self, ticket_number: str) -> str:
        """Build ticket URL from template."""
        if not self.ticket_url_template:
            return ""
        return self.ticket_url_template.replace("###", ticket_number)
    
    def build_embed(self, tickets: list[dict], area_name: str) -> dict:
        """Build Discord embed payload."""
        # Limit to 25 fields (Discord max per embed)
        fields = []
        
        for ticket in tickets[:25]:
            ticket_num = ticket.get("ticket_number", "Unknown")
            ticket_type = ticket.get("ticket_type", "Unknown").capitalize()
            status = ticket.get("status", "Unknown")
            address = ticket.get("address", "")
            city = ticket.get("city", "")
            
            # Format age
            released_at = ticket.get("released_at")
            age_str = self._format_age(released_at) if released_at else "Unknown"
            
            # Build ticket link for the value (field names don't support markdown)
            url = self._ticket_url(ticket_num)
            if url:
                ticket_link = f"[View Ticket]({url})"
            else:
                ticket_link = ""
            
            value = f"**Type:** {ticket_type}\n**Status:** {status}\n**Address:** {address}, {city}\n**Age:** {age_str}"
            if ticket_link:
                value += f"\n{ticket_link}"
            
            fields.append({
                "name": f"Ticket {ticket_num}",
                "value": value,
                "inline": False,
            })
        
        if len(tickets) > 25:
            fields.append({
                "name": "More Tickets",
                "value": f"+{len(tickets) - 25} additional tickets in this area.",
                "inline": False,
            })
        
        # Embed title with optional webpage link
        if self.webpage_url:
            title = f"811 Ticket Notification: {area_name}"
        else:
            title = f"811 Ticket Notification: {area_name}"
        
        embed = {
            "title": title,
            "description": f"**{len(tickets)} ticket(s)** found in the notification area during the daily poll.",
            "color": 0x3B82F6,  # Blue
            "fields": fields,
            "footer": {
                "text": "Ticket Dashboard",
            },
        }
        
        if self.webpage_url:
            embed["url"] = self.webpage_url
        
        return embed
    
    def _format_age(self, released_at_str: str) -> str:
        """Format age as human readable."""
        from datetime import datetime
        
        try:
            released = datetime.fromisoformat(released_at_str.replace("Z", "+00:00"))
            now = datetime.now(released.tzinfo)
            delta = now - released
            
            days = delta.days
            hours = delta.seconds // 3600
            minutes = (delta.seconds % 3600) // 60
            
            if days > 0:
                return f"{days}d {hours}h"
            elif hours > 0:
                return f"{hours}h {minutes}m"
            else:
                return f"{minutes}m"
        except Exception:
            return "Unknown"
    
    async def send(self, tickets: list[dict], area_name: str) -> bool:
        """Send Discord webhook notification. Returns True on success."""
        embed = self.build_embed(tickets, area_name)
        
        payload = {
            "embeds": [embed],
            "username": "Ticket Dashboard",
        }
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.webhook_url,
                    json=payload,
                    timeout=10.0,
                )
                if response.status_code not in (200, 204):
                    print(f"Discord send failed: HTTP {response.status_code} - {response.text[:500]}")
                    return False
                return True
        except Exception as e:
            import traceback
            print(f"Discord send failed: {e}")
            traceback.print_exc()
            return False
