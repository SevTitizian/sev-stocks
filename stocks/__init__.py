"""Getting the data and doing the math.

market_data: the top 50, the watchlist and their prices
news: headlines from Yahoo Finance, and the events read from them
keyword_reader, claude_reader: two ways to read headlines into events
reader: picks a reader for each stock, and reads many stocks at once
estimates: from events to expected moves, and the move since the news
earnings: report dates and report-day moves
movers: stocks moving more than usual today
track_record: saving estimates and checking them three trading days later,
  in news_log.json or a Postgres database
daily: the once-a-day job that reads the news with nobody looking
storage: where the app saves files between runs, and its settings

The dashboard in tabs/ draws what these work out.
"""
