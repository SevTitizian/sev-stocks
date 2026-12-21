"""The dashboard's tabs, one module each. Each has a show() that draws its tab.

shared and news_scan hold what several tabs use: formatting and colors, and
reading the news while the page is open.
"""

from tabs import (earnings, news_impact, rankings, sector_map, stock_detail,  # noqa: F401
                  track_record, why_its_moving)
