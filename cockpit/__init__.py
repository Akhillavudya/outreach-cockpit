"""Outreach cockpit - manual WhatsApp outreach on top of the lead generator.

Reads leads from data/leads.db and writes outreach state to its own two
tables. It never touches the lead-gen pipeline or the `leads` table.
"""
