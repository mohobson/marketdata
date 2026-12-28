#!/usr/bin/python3

from robin_stocks import robinhood as rs
import time
import smtplib
import os
import sys
import pandas as pd
import requests
import datetime
import html
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# # if I need to use Postmark
# from postmarker.core import PostmarkClient

# problems that didn't stop the job; these are listed in the report email
warnings = []

def warn(message):
    print('WARNING: ' + message)
    warnings.append(message)

def get_third_friday(): # modified to two fridays from next
    today = datetime.date.today()
    third_friday = today + datetime.timedelta((4-today.weekday()) % 7) + datetime.timedelta(7) + datetime.timedelta(7)
    return third_friday

def get_upcoming_earnings(ticker):
    earnings = rs.stocks.get_earnings(ticker, info=None) # gather earnings data
    try:
        earning = earnings[-1]
        report = earning['report']
        date = report['date']
        earnings_coming_up = date
    except IndexError:
        d = {}
        di = {}
        d['report'] = 'N/A'
        earnings_coming_up = d
    return earnings_coming_up

def get_watchlist_tickers(name):
    watchlist_tickers = []
    watchlists = rs.account.get_watchlist_by_name(name=name, info=None)
    results = watchlists['results']
    for result in results:
        watchlist_tickers.append(result['symbol'])
    return watchlist_tickers

def get_most_active_tickers():
    # Yahoo's 100 most traded US stocks. Replaces rs.markets.get_top_100(), which
    # stopped working when Robinhood removed its top 100 list.
    # Uses its own session so the Robinhood login is never sent to Yahoo.
    with requests.Session() as session:
        retry = Retry(total=3, backoff_factor=2, status_forcelist=[429, 500, 502, 503, 504],
                      respect_retry_after_header=False)
        session.mount('https://', HTTPAdapter(max_retries=retry))
        response = session.get('https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved',
                               params={'scrIds': 'most_actives', 'count': 100},
                               headers={'User-Agent': 'Mozilla/5.0'}, # Yahoo often rejects the default one
                               timeout=30)
    response.raise_for_status()
    quotes = response.json()['finance']['result'][0]['quotes']
    # Yahoo writes share classes as BRK-B, Robinhood as BRK.B
    tickers = [quote['symbol'].replace('-', '.') for quote in quotes if quote.get('quoteType') == 'EQUITY']
    if not tickers:
        raise RuntimeError('Yahoo returned no stocks')
    return tickers

def get_tickers():
    # if one list can't be loaded, carry on with the others
    tickers = []
    try:
        tickers += get_most_active_tickers()
    except Exception as e:
        warn('Could not load the Yahoo most active stocks: ' + repr(e))
    for name in ['weed stocks', 'State Street Sectors', 'Vanguard Sectors', 'watchlist']:
        try:
            tickers += get_watchlist_tickers(name)
        except Exception as e:
            warn('Could not load watchlist "' + name + '": ' + repr(e))
    tickers = ticker_cleanup(tickers)
    if not tickers:
        raise RuntimeError('No tickers could be loaded from Robinhood')
    return tickers

def ticker_cleanup(tickers):
    clean_tickers = []
    for ticker in tickers:
        if ticker and ticker not in clean_tickers:
            clean_tickers.append(ticker)
    return clean_tickers

def create_dataframe(d):
    #print(d)
    columns = []
    df_list = []
    count = 0
    for item in d:
        temp_list = []
        if item != None:
            for key, value in item.items():
                try:
                    value = round(float(value), 3)
                except:
                    pass
                if count == 0:
                    columns.append(str(key))
                temp_list.append(value)
            count+=1
            df_list.append(temp_list)
    df = pd.DataFrame(df_list, columns=columns)
    #print(df)
    return df
    



def sendgrid_email_with_attachment(toaddr, fromaddr, subject, filename, filepath):
    # using SendGrid's Python Library
    # https://github.com/sendgrid/sendgrid-python

    # MAY NEED TO ADD THESE TO DOCKERFILE: 
    # pip install certifi
    # /Applications/Python\ 3.9/Install\ Certificates.command

    import base64
    from sendgrid import SendGridAPIClient
    from sendgrid.helpers.mail import (Mail, Attachment, FileContent, FileName, FileType, Disposition)
    
    from dotenv import load_dotenv
    load_dotenv()

    warning_html = ''
    if warnings:
        items = ''.join('<li>' + html.escape(w) + '</li>' for w in warnings)
        warning_html = '<p>Problems during this run:</p><ul>' + items + '</ul>'

    message = Mail(
        to_emails=toaddr,
        subject=subject,
        from_email=fromaddr,
        html_content='<strong>Robinhood report, see attached. You may be interested in the charts below.</strong>' + warning_html
    )

    with open(filename, 'rb') as f:
        data=f.read()
        f.close()
    encoded_file = base64.b64encode(data).decode()

    attachedFile = Attachment(
        FileContent(encoded_file),
        FileName(filename),
        FileType('application/xlsx'),
        Disposition('attachment')
    )
    
    import os

    a_list = [attachedFile]
    
    for file in os.listdir('.'):
        if file.endswith('.png'):
            with open(file, 'rb') as f:
                data=f.read()
                f.close()
            encoded_chart = base64.b64encode(data).decode()
            attach_chart = Attachment(
                FileContent(encoded_chart),
                FileName(file),
                FileType('image/png'),
                Disposition('attachment')
            )
            a_list.append(attach_chart)


    message.attachment = a_list
    
    # errors are handled by the caller, so a failed send is never reported as sent
    sg = SendGridAPIClient(os.environ.get('SENDGRID_API_KEY'))
    response = sg.send(message)
    print(response.status_code)
    print(response.body)
    print(response.headers)

# ## Basic Layout for using Postmark if needed 

# # Send an email with the Postmark Python library
# # Learn more -> https://postmarkapp.com/send-email/python

# def send_postmark_email(toaddr, fromaddr, subject, filename, filepath):
#     from dotenv import load_dotenv
#     load_dotenv()

#     # Create an instance of the Postmark client
#     postmark = PostmarkClient(server_token=os.getenv('POSTMARK_SERVER_API_TOKEN'))

#     # Send an email
#     postmark.emails.send(
#     From=fromaddr,
#     To=toaddr,
#     Subject=subject,
#     HtmlBody='Hello'
#     )

# send_postmark_email('mthobson@ncsu.edu', 'mthobson@ncsu.edu', 'subject', 'filename', 'filepath')

def send_email_with_attachment(toaddr, subject, filename, filepath):
    from dotenv import load_dotenv
    load_dotenv()
    EMAIL_PASS = os.getenv('EMAIL_PASS')
    fromaddr = "insert_email@email.com"

    msg = MIMEMultipart()

    msg['From'] = fromaddr
    msg['To'] = toaddr
    msg['Subject'] = subject

    body = "Robinhood Report. See attached."

    msg.attach(MIMEText(body, 'plain'))

    try:
        attachment = open(filepath, "rb")
        part = MIMEBase('application', 'octet-stream')
        part.set_payload((attachment).read())
        encoders.encode_base64(part)
        part.add_header('Content-Disposition', "attachment; filename= %s" % filename)

        msg.attach(part)
    except:
        print('SOMETHING WENT WRONG ATTACHING FILE')

    server = smtplib.SMTP('smtp.gmail.com', 587)
    server.starttls()
    try:
        server.login(fromaddr, EMAIL_PASS)
    except smtplib.SMTPAuthenticationError:
        print('SMTP AuthenticationError')
    text = msg.as_string()
    try:
        server.sendmail(fromaddr, toaddr, text)
    except smtplib.SMTPSenderRefused:
        print('SMTP SenderRefused')
    server.quit()

#send_email_with_attachment('insert_email@email.com', 'test', None, None)

# this is a way to write a log file where exceptions are raised. exception is currently hard coded.
# import traceback
# try:
#     raise Exception('This is an error message.')
# except:
#     errorFile = open('errorInfo.txt', 'w')
#     errorFile.write(traceback.format_exc())
#     errorFile.close()
#     print('The traceback info was written to errorInfo.txt.')