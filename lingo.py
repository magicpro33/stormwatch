"""Stock-market lingo for the Help tab.

Tiers run from the words heard most often to the ones heard least.
Each line is: term | definition | plain-English meaning.
"""
from __future__ import annotations

import html as _html
import re

import streamlit as st

_EVERYDAY = """
Bull / bullish | Expecting prices to rise. | You think the stock is going up.
Bear / bearish | Expecting prices to fall. | You think the stock is going down.
Bull market | A long stretch of rising prices, often a 20% gain from a low. | Most stocks have been climbing for a while.
Bear market | A drop of 20% or more from a recent high. | The market is in a deep, lasting slump.
Correction | A drop of about 10% from a recent high. | A noticeable dip that is smaller than a bear market.
Long | Owning a stock or betting it will rise. | You bought it and want the price to go up.
Short | Selling borrowed shares, hoping to buy them back cheaper. | You make money if the price falls.
Ticker | The short letter code for a stock, like AAPL. | The stock's nickname on the exchange.
Shares | Units of ownership in a company. | Each share is a tiny slice of the company.
Portfolio | All the investments you hold. | Everything in your investing basket.
Position | A holding you currently own or are short. | One of your open bets.
Buy the dip / BTD | Buying after a price drop. | Grabbing a stock while it is on sale.
Dip | A short drop in price. | A quick markdown.
Rally | A stretch of rising prices. | Prices are bouncing or climbing.
Selloff / sell-off | A fast, broad drop as many people sell. | Everyone heads for the exit at once.
Crash | A sudden, severe market drop. | Prices fall off a cliff.
ATH | All-time high, the highest price ever. | The stock has never been this expensive.
ATL | All-time low, the lowest price ever. | The stock has never been this cheap.
52-week high / low | The highest or lowest price over the past year. | The top and bottom of the last twelve months.
Green / red | Up or down for the day. | Green means you are making money; red means you are losing it.
P&L / PnL | Profit and loss. | How much you have made or lost.
ROI | Return on investment. | What you earned compared with what you put in.
YTD | Year to date, from January 1 until now. | How it has done so far this year.
YoY | Year over year, compared with the same period last year. | This year versus last year.
QoQ | Quarter over quarter, compared with the previous quarter. | This quarter versus the one before.
MoM | Month over month. | This month versus last month.
Q1–Q4 | The four three-month quarters of a year. | Q1 is the first quarter; Q4 is the last.
FY | Fiscal year, a company's own 12-month accounting year. | The company's business year, which may not start in January.
Earnings | A company's profit, or the report that announces it. | The company's report card on how much money it made.
EPS | Earnings per share, profit divided by shares. | How much profit each share earned.
P/E | Price-to-earnings ratio, share price divided by EPS. | How many dollars you pay for each $1 of yearly profit. A P/E of 20 means $20 for $1 of profit.
Revenue / top line | Total sales before costs. | All the money coming in the door.
Net income / bottom line | Profit left after all costs and taxes. | What the company actually keeps.
Market cap / mkt cap | Share price times the number of shares. | The price tag on the whole company.
Dividend | Cash a company pays out to shareholders. | A paycheck for owning the stock.
Dividend yield | Yearly dividend divided by the share price. | A 4% yield pays $4 a year on a $100 stock.
ETF | Exchange-traded fund, a basket of investments that trades like one stock. | One purchase that buys a whole group of stocks.
Index | A measure that tracks a group of stocks. | A scoreboard for part of the market.
S&P 500 / SPX | An index of about 500 large U.S. companies. | The usual yardstick for the U.S. stock market.
Dow / DJIA | The Dow Jones Industrial Average, 30 large U.S. companies. | The old, famous stock index you hear on the news.
Nasdaq | A major U.S. exchange, and the tech-heavy index named after it. | Where many tech companies trade.
NYSE | New York Stock Exchange. | The biggest traditional U.S. stock exchange.
SPY | An ETF that tracks the S&P 500. | The most traded way to buy the S&P 500.
QQQ | An ETF that tracks the Nasdaq-100. | A popular way to buy the big tech-heavy index.
IPO | Initial public offering, a company's first sale of shares to the public. | The day a private company goes public.
Volume | The number of shares traded in a period. | How busy the stock is.
Volatility / vol | How much and how fast a price swings. | How bumpy the ride is.
VIX | The Cboe Volatility Index, expected 30-day swings in the S&P 500. | The market's fear gauge. Higher means more nervous.
Open / close | The start and end of the regular trading day. | The opening bell and the closing bell.
EOD | End of day. | At the close of trading.
Premarket / PM | Trading before the regular 9:30 a.m. ET open. | Early-morning trading.
After hours / AH | Trading after the 4:00 p.m. ET close. | Evening trading, often when earnings come out.
BMO / AMC | Before market open / after market close. | When a company releases its earnings.
Market order | An order to buy or sell right away at the best available price. | Get me in or out now, whatever the price.
Limit order | An order that fills only at your price or better. | I will only buy if it is this cheap or cheaper.
Stop-loss / SL | An order that sells if the price falls to a set level. | An emergency exit that limits how much you can lose.
Take profit / TP | Selling to lock in a gain. | Cashing out a winner.
Entry / exit | The price where you open or close a trade. | Where you get in and where you get out.
Price target / PT | An analyst's estimate of where a stock will trade, often in 12 months. | Where Wall Street thinks the stock is headed.
Upgrade / downgrade | An analyst raises or lowers their rating on a stock. | A pro changes their opinion for better or worse.
Buy / hold / sell | The basic analyst ratings. | Buy it, keep it, or get out.
Beat / miss | Results better or worse than analysts expected. | The company did better or worse than people guessed.
Guidance | A company's own forecast for future results. | Management telling you what they expect next.
Catalyst | An event that can move a stock. | The spark that gets a stock moving.
Priced in | News the market has already reacted to. | Everyone already knew, so the price already reflects it.
FOMO | Fear of missing out. | Buying because everyone else is making money.
FUD | Fear, uncertainty, and doubt. | Scary talk meant to make people sell.
Hype | Excitement that pushes a price up fast. | Buzz that may be bigger than the business.
Pump | A sharp price jump, often driven by hype. | The price shoots up.
Dump | A sharp selloff, or selling a large amount quickly. | The price gets slammed down.
Pump and dump | Hyping a stock to raise its price, then selling into the buyers. | A scam where promoters cash out on late buyers.
To the moon | Slang for a huge price rise. | People expect the price to skyrocket.
Bagholder | Someone stuck holding a stock that has fallen hard. | You bought high and are left holding the bag.
Diamond hands | Holding through big swings without selling. | Refusing to sell no matter what.
Paper hands | Selling quickly at the first sign of trouble. | Panicking and bailing out.
YOLO | You only live once, a reckless all-in trade. | Betting big on a long shot.
HODL | Holding an investment for the long run. | Buy and sit tight.
DD | Due diligence, research before investing. | Doing your homework on a stock.
NFA | Not financial advice. | This is just my opinion.
Retail | Individual investors. | Everyday people trading their own money.
Institutional | Banks, funds, and other large investors. | The big money.
Whale | An investor with enough money to move prices. | A very large buyer or seller.
Smart money | Experienced or institutional investors. | The pros who supposedly know what is coming.
Blue chip | A large, well-established, financially solid company. | A household-name company people trust.
Penny stock | A very low-priced, usually small and risky stock. | A cheap stock that can swing wildly.
Large cap | A company worth about $10 billion or more. | A big company.
Mid cap | A company worth roughly $2 to $10 billion. | A medium-sized company.
Small cap | A company worth roughly $300 million to $2 billion. | A smaller company.
Sector | A broad group of similar businesses. | Tech, energy, healthcare, and so on.
Diversification | Spreading money across many investments. | Not putting all your eggs in one basket.
DCA | Dollar-cost averaging, investing a fixed amount on a schedule. | Buying a little every month no matter the price.
Compounding | Earning returns on earlier returns. | Your gains start making their own gains.
Margin | Borrowed money from a broker used to trade. | Trading with a loan.
Leverage | Using borrowed money to make a bigger bet. | Amplifying gains and losses.
Margin call | A broker's demand for more cash when a leveraged account falls too far. | The broker says add money or we sell your stocks.
Hedge | A trade that offsets risk in another position. | Insurance for your investment.
Liquidity | How easily something can be bought or sold without moving its price. | How easy it is to get in and out.
Bid / ask | The highest price buyers offer and the lowest price sellers want. | What buyers will pay and what sellers want.
Spread | The gap between the bid and the ask. | The hidden cost of trading.
Call | An option giving the right to buy at a set price. | A bet that the price will go up.
Put | An option giving the right to sell at a set price. | A bet that the price will go down, or insurance against a drop.
Options | Contracts to buy or sell a stock at a set price before a set date. | A cheaper, riskier way to bet on a stock's move.
Futures | Contracts to buy or sell an asset at a set price on a future date. | A deal made today for a price later.
Short squeeze | A fast rise as short sellers are forced to buy back shares. | People betting against a stock panic and buy, pushing it even higher.
Meme stock | A stock driven by social-media hype. | A stock the internet made popular.
Inflation | A general rise in prices. | Your dollar buys less over time.
Recession | A broad decline in the economy. | The economy is shrinking.
Fed | The Federal Reserve, the U.S. central bank. | The group that sets U.S. interest rates.
Rate cut / rate hike | The Fed lowering or raising interest rates. | Borrowing gets cheaper or more expensive.
CPI | Consumer Price Index, a measure of consumer inflation. | How much everyday prices have gone up.
GDP | Gross domestic product, the value of everything an economy produces. | The size of the economy.
Bonds | Loans investors make to governments or companies. | You lend money and get interest back.
Yield | The income an investment pays, as a percent of its price. | What it pays you each year.
Broker | The firm that holds your account and places your trades. | The app or company you trade through.
Watchlist | A list of stocks you are following. | Stocks you are keeping an eye on.
Paper trading | Practicing with fake money. | A trading simulator.
Day trading | Buying and selling within the same day. | In and out before the close.
Swing trading | Holding trades for days to weeks. | Catching a move over several days.
Investing | Holding assets for the long term. | Owning businesses for years.
"""

_COMMON = """
Support | A price level where buying has tended to stop a drop. | The floor under the price.
Resistance | A price level where selling has tended to stop a rise. | The ceiling above the price.
Breakout | Price moves above resistance. | The stock punches through the ceiling.
Breakdown | Price moves below support. | The stock falls through the floor.
Trend | The general direction of price over time. | Whether it is mostly going up, down, or sideways.
Uptrend / downtrend | A series of higher highs and lows, or lower highs and lows. | Stairs going up or stairs going down.
Pullback / retracement | A temporary move against the main trend. | A breather inside a bigger move.
Reversal | A change in the direction of the trend. | The stock turns around.
Consolidation | Price moving sideways in a range. | The stock is resting before its next move.
Range | The area between a recent high and low. | The box the price is stuck in.
Range position / RangePos | Where price sits inside a recent high-low range. | 0% is at the bottom of the box; 100% is at the top.
Gap up / gap down | Opening well above or below the prior close. | The price jumps overnight and leaves a hole on the chart.
Gap fill | Price returning to the level before a gap. | The stock goes back to close the hole.
Candlestick | A chart bar showing open, high, low, and close. | Each candle is one period of trading.
OHLC | Open, high, low, close. | The four prices that describe a trading period.
Wick / shadow | The thin line above or below a candle body. | How far price poked before coming back.
MA | Moving average, the average price over a set number of periods. | A smoothed line that shows the trend.
SMA | Simple moving average, an equal-weighted average. | The plain average of recent prices.
EMA | Exponential moving average, which weights recent prices more. | A moving average that reacts faster.
MA50 / MA200 | The 50-day and 200-day moving averages. | Popular trend lines for the medium and long term.
Golden cross | The 50-day average crossing above the 200-day average. | A classic sign that a longer uptrend may be starting.
Death cross | The 50-day average crossing below the 200-day average. | A classic warning that a longer downtrend may be starting.
RSI | Relative Strength Index, a 0–100 momentum gauge. | Above 70 looks overheated; below 30 looks beaten down.
Overbought | Price has risen so fast it may be due for a pause. | Too hot, too fast.
Oversold | Price has fallen so fast it may be due for a bounce. | Beaten up and possibly ready to bounce.
MACD | Moving Average Convergence Divergence, a trend and momentum indicator. | Shows whether momentum is picking up or fading.
Momentum | The strength and speed of a price move. | How much steam is behind the move.
RVOL | Relative volume, current volume compared with its average. | 2x means twice as busy as usual.
VWAP | Volume-weighted average price for the day. | The average price traders actually paid today.
TA | Technical analysis, studying charts and price patterns. | Reading the chart.
FA | Fundamental analysis, studying a company's business and finances. | Reading the company's books.
Fundamentals | A company's sales, profits, debt, and business health. | How the actual business is doing.
Technicals | Chart-based signals. | What the price action is saying.
Price action | How price moves over time. | What the chart is doing right now.
Setup | A chart or market condition a trader looks for before entering. | The situation you wait for before trading.
R:R / R/R | Reward-to-risk ratio. | How much you could make for each dollar you risk.
R | One unit of risk, the amount lost if your stop is hit. | A 2R win made twice what you risked.
Position sizing | Choosing how much money to put into a trade. | Deciding how big to bet.
Risk management | Rules that limit losses. | Protecting your account from one bad trade.
Drawdown | The drop from a peak to a low. | How far your account fell from its high.
Trailing stop | A stop-loss that moves up as price rises. | An exit that follows the price upward to protect gains.
Breakeven / BE | The price where a trade neither makes nor loses money. | Getting your money back.
Cost basis | What you paid for an investment. | Your average purchase price.
Averaging down | Buying more of a falling stock to lower your average cost. | Adding to a loser so your average price drops.
Scaling in / out | Buying or selling in pieces. | Easing in or easing out.
Trim | Selling part of a position. | Taking a little off the table.
Unrealized gain/loss | A gain or loss on something you still hold. | Paper profit or paper loss.
Realized gain/loss | A gain or loss locked in by selling. | The profit or loss you actually took.
Capital gains | Profit from selling an investment. | Money made when you sell for more than you paid.
Chg% | Percent change from the prior close. | How much it moved today.
5D / 21D | Over the last 5 or 21 trading sessions. | About one week and about one month.
TTM | Trailing twelve months. | The last full year of results.
Trailing P/E | P/E using the past year's earnings. | Price compared with what the company already earned.
Forward P/E / Fwd PE | P/E using expected future earnings. | Price compared with what the company is expected to earn.
Forward EPS | Expected future earnings per share. | What analysts think each share will earn next year.
P/B | Price-to-book ratio, price divided by book value per share. | Price compared with the company's net worth on paper.
P/S | Price-to-sales ratio. | How much you pay for each $1 of sales.
PEG | P/E divided by the earnings growth rate. | A P/E adjusted for growth. Around 1 is often seen as fair.
Earnings yield | EPS divided by share price, the inverse of P/E. | The profit you get for each dollar invested.
Gross margin | Revenue left after the direct cost of making the product. | How much is left after paying to make what you sell.
Operating margin | Revenue left after running the business. | Profit from the core business.
Net margin / profit margin | Net income divided by revenue. | How many cents of each sales dollar become profit.
FCF | Free cash flow, operating cash flow minus capital spending. | The spare cash a company has after keeping the business running.
FCF yield | Free cash flow divided by market cap. | How much spare cash you get for the price you pay.
ROE | Return on equity, profit divided by shareholders' equity. | How well the company turns owners' money into profit.
ROA | Return on assets. | How well the company uses what it owns to make profit.
ROIC | Return on invested capital. | How much profit the company earns on the money put into the business.
D/E | Debt-to-equity ratio. | How much the company owes compared with what owners have in it.
Current ratio | Current assets divided by current liabilities. | Whether the company can pay its bills this year.
Balance sheet | A snapshot of assets, debts, and equity. | What the company owns and owes.
Income statement | A report of revenue, costs, and profit. | The company's profit report.
Cash flow | Money moving in and out of a business. | The actual cash, as opposed to accounting profit.
Buyback | A company buying back its own shares. | The company invests in itself and leaves fewer shares outstanding.
Dilution | Issuing new shares, which shrinks each owner's stake. | Your slice of the pie gets smaller.
Stock split | Dividing each share into more shares at a lower price. | Cutting the same pizza into more slices.
Reverse split | Combining shares into fewer shares at a higher price. | Merging slices into bigger ones, often a sign of a weak stock.
Float | Shares available for public trading. | The shares people can actually buy and sell.
Shares outstanding | All shares currently held by investors. | The total number of shares that exist.
Short interest / SI | The number or percent of shares sold short. | How many people are betting against the stock.
Days to cover / DTC | Short interest divided by average daily volume. | How many days it would take shorts to buy back their shares.
Cover | Buying back shares to close a short. | Exiting a bet against the stock.
Insider | A company officer, director, or large owner. | Someone on the inside of the company.
Insider buying | Insiders purchasing their own company's stock. | The bosses are putting their own money in.
Form 4 | The SEC filing that reports insider trades. | The public record of what insiders bought or sold.
SEC | Securities and Exchange Commission, the main U.S. market regulator. | The stock market's police.
10-K | A company's annual report filed with the SEC. | The yearly deep dive into the business.
10-Q | A company's quarterly report filed with the SEC. | The quarterly update.
8-K | A filing for a major company event. | Breaking company news filed with regulators.
Earnings call | A conference call where management discusses results. | The Q&A after the report card.
Consensus | The average of analyst estimates. | What Wall Street as a group expects.
Whisper number | An unofficial earnings expectation. | What traders secretly think the company will report.
Beat and raise | Beating estimates and raising guidance. | Good results plus a better outlook.
Sell the news | Selling after expected good news arrives. | Buy the rumor, sell the news.
Priced for perfection | A price that assumes everything goes right. | Any small disappointment could knock it down.
Value stock | A stock that looks cheap compared with its business. | A bargain-priced company.
Growth stock | A company expected to grow faster than average. | A fast-growing company, often priced high.
Undervalued / overvalued | Priced below or above what the business seems worth. | On sale, or too expensive.
Moat | A lasting competitive advantage. | The wall that keeps competitors out.
Pricing power | The ability to raise prices without losing customers. | Customers keep buying even when prices go up.
Cyclical | A business that rises and falls with the economy. | Does great in booms and poorly in busts.
Defensive | A business that holds up in downturns. | Necessities like utilities and groceries.
Rotation | Money moving from one sector or style to another. | Investors switch from one group of stocks to another.
Risk-on / risk-off | Investors chasing riskier assets or fleeing to safer ones. | Greed mode or fear mode.
Safe haven | An asset people buy during turmoil, like gold or Treasuries. | Where money hides when things get scary.
Sentiment | The overall mood of investors. | Whether the crowd feels hopeful or scared.
Capitulation | Investors giving up and selling in panic. | The moment people throw in the towel.
Dead cat bounce | A brief rebound during a longer decline. | A fake recovery on the way down.
Catching a falling knife | Buying a stock that is dropping fast. | Trying to grab something that is still crashing.
Bull trap | A false breakout that reverses lower. | It looked like a breakout and then failed.
Bear trap | A false breakdown that reverses higher. | It looked like a collapse and then recovered.
Fakeout | A breakout or breakdown that quickly fails. | A head fake on the chart.
Chop / choppy | Price moving back and forth with no clear trend. | A messy, directionless market.
Rip | A fast, strong rise. | The stock tears higher.
Tank / crater | A steep drop. | The stock falls hard.
Bleed | A slow, steady decline. | Losing value little by little.
Squeeze | A sharp move that forces traders on the wrong side to exit. | Trapped traders scramble out.
Parabolic | A price rising at an accelerating, nearly vertical rate. | Going straight up.
Blow-off top | A final spike before a sharp reversal. | The last burst of excitement before the drop.
Bottom fishing | Trying to buy at the lowest point. | Hunting for the exact low.
Top / bottom | The high or low point of a move. | The peak or the trough.
Reclaim | Price moving back above a level it had lost. | Winning back lost ground.
Retest | Price returning to a level it just broke. | Checking whether the old ceiling now works as a floor.
Higher high / higher low | Each peak or dip is above the last one. | The staircase of an uptrend.
Lower high / lower low | Each peak or dip is below the last one. | The staircase of a downtrend.
Double top / double bottom | Two peaks or two dips at about the same level. | Price hit the same wall or floor twice.
Head and shoulders | A three-peak pattern that can signal a top. | A chart shape that often warns of a downturn.
Bull flag / bear flag | A short pause after a sharp move, often followed by continuation. | A quick rest before the move continues.
Cup and handle | A rounded bottom followed by a small dip. | A teacup shape that traders read as bullish.
Triangle | Price squeezing between converging trend lines. | The range gets tighter before a breakout.
Trendline | A line drawn along highs or lows. | A ruler laid along the trend.
Pivot | A turning point or a calculated support/resistance level. | A key price where direction may change.
Bollinger Bands | Bands drawn around a moving average based on volatility. | A channel that widens when price gets jumpy.
ATR | Average True Range, the typical size of a price bar. | How far the stock usually moves in a day.
Divergence | Price and an indicator moving in opposite directions. | The chart says one thing and the indicator disagrees.
Relative strength / RS | How a stock performs compared with the market. | Whether it is beating or lagging the market.
Beta | How much a stock moves relative to the market. | A beta of 1.5 tends to move 1.5% when the market moves 1%.
Alpha | Return above what the market or a benchmark would explain. | The extra return from skill or an edge.
Benchmark | The index used to judge performance. | The score you are trying to beat.
Outperform / underperform | Doing better or worse than the market. | Beating or trailing the pack.
Overweight / underweight | Holding more or less than a benchmark does. | Leaning into or away from something.
Annualized volatility / ann. vol | Volatility scaled to a one-year figure. | The typical yearly swing size.
Strike | The price at which an option can be exercised. | The locked-in price on an option.
Expiration / expiry | The date an option or futures contract ends. | The deadline on the contract.
Premium | The price paid for an option. | What the option costs.
ITM | In the money, an option with intrinsic value. | The option would be worth exercising right now.
OTM | Out of the money, an option with no intrinsic value. | The stock has not reached the strike yet.
ATM | At the money, strike near the current price. | The strike is right where the stock is.
DTE | Days to expiration. | How many days are left on the option.
0DTE | An option expiring the same day. | A same-day lottery-style option.
IV | Implied volatility, the swing size priced into options. | How big a move the options market expects.
IV crush | A sharp drop in implied volatility after an event. | Options lose value once the big news is out.
Covered call | Selling a call against shares you own. | Getting paid to agree to sell your shares at a higher price.
Cash-secured put | Selling a put while holding cash to buy the shares. | Getting paid to agree to buy a stock lower.
LEAPS | Long-dated options, often a year or more out. | Options with a long runway.
Greeks | Measures of option risk: delta, gamma, theta, vega. | The dials that show how an option's price reacts.
Delta | How much an option moves for a $1 move in the stock. | How closely the option follows the stock.
Theta | Time decay of an option. | The option loses a little value every day.
Gamma | How fast delta changes. | The accelerator on an option's sensitivity.
Vega | Sensitivity to changes in implied volatility. | How much fear or calm changes the option price.
Open interest / OI | The number of outstanding option or futures contracts. | How many contracts are still open.
Exercise / assignment | Using an option, or being required to fulfill one. | The contract gets acted on.
Roll | Closing one contract and opening a later one. | Pushing the deadline further out.
Hedge fund | A private investment fund using varied strategies. | A fund for wealthy or institutional investors.
Mutual fund | A pooled fund priced once a day. | A shared basket of investments run by a manager.
Index fund | A fund that tracks an index. | A low-cost way to own the whole market.
AUM | Assets under management. | How much money a fund manages.
Expense ratio | The yearly fee a fund charges. | What it costs to own the fund.
REIT | Real estate investment trust. | A company that owns property and pays out most of its income.
ADR | American depositary receipt, a foreign company's shares traded in the U.S. | A way to buy foreign stocks on U.S. exchanges.
OTC | Over the counter, traded outside a major exchange. | Stocks traded off the main exchanges, often riskier.
Micro cap | A company worth roughly $50 to $300 million. | A very small company.
Mega cap | A company worth $200 billion or more. | The giants of the market.
Magnificent 7 / Mag 7 | A group of dominant mega-cap tech companies. | The handful of giants that drive much of the market.
M&A | Mergers and acquisitions. | Companies combining or buying each other.
Buyout / takeover | One company or investor buying control of another. | Someone buys the whole company.
Spin-off | A company separating a division into its own stock. | A piece of the company becomes its own business.
Offering | A company selling new shares. | The company raises cash by issuing stock.
Lockup | A period after an IPO when insiders cannot sell. | Insiders are frozen until the lockup ends.
Delisting | Removal of a stock from an exchange. | The stock gets kicked off the exchange.
Halt | A temporary pause in trading. | Trading is frozen for a bit.
Circuit breaker | An automatic market-wide pause after a large drop. | A timeout to calm panic.
Slippage | Getting a worse price than expected. | The fill came in worse than you wanted.
Fill | The execution of an order. | Your order went through.
GTC | Good till canceled, an order that stays open until filled or canceled. | Leave this order waiting until I cancel it.
Day order | An order that expires at the end of the day. | Only try to fill this today.
Stop-limit | A stop that becomes a limit order when triggered. | An exit with a price floor, which may not fill in a fast drop.
OCO | One cancels the other, two linked orders. | If one order fills, the other is canceled.
Bracket order | An entry with a take-profit and stop-loss attached. | A trade with both exits set up front.
Level 2 / L2 | The order book showing bids and asks at several prices. | A view of the waiting buyers and sellers.
Order book | The list of open buy and sell orders. | The line of people waiting to trade.
Tape | The stream of trades as they happen. | The live flow of buying and selling.
Dark pool | A private venue for large trades. | Big trades done out of public view.
Market maker | A firm that quotes both bids and asks. | The middleman who keeps trading flowing.
HFT | High-frequency trading by computers. | Robots trading in fractions of a second.
Algo | An automated trading program. | A computer following trading rules.
Quant | Quantitative investing using math and data. | Investing by the numbers.
Backtest | Testing a strategy on past data. | Seeing how an idea would have worked in the past.
Screener | A tool that filters stocks by rules. | A search engine for stocks.
Scalping | Many quick trades for tiny gains. | Grabbing pennies over and over.
PDT | Pattern day trader, the old rule requiring $25,000 for frequent day trading. | FINRA replaced it in 2026 with intraday margin rules, though some brokers may still be phasing the change in.
T+1 | Trades settle one business day after the trade. | The cash and shares officially change hands the next business day.
Wash sale | Selling at a loss and buying back within 30 days, which disallows the tax loss. | You cannot claim the tax loss if you jump right back in.
DRIP | Dividend reinvestment plan. | Dividends automatically buy more shares.
Ex-dividend date | The first day a buyer no longer gets the upcoming dividend. | Buy on or after this day and you miss that payout.
Payout ratio | The share of earnings paid as dividends. | How much of the profit goes to shareholders.
IRA / 401(k) | Tax-advantaged retirement accounts. | Retirement savings with tax breaks.
Roth IRA | A retirement account funded with after-tax money that grows tax-free. | Pay tax now, withdraw tax-free later.
FOMC | Federal Open Market Committee, the Fed group that sets rates. | The Fed's rate-setting meeting.
Fed funds rate | The overnight rate banks charge each other. | The base interest rate the Fed steers.
bp / bps | Basis point, one hundredth of a percent. | 25 bps is 0.25%.
Hawkish / dovish | Favoring higher rates or lower rates. | Hawks fight inflation; doves support growth.
PCE | Personal Consumption Expenditures price index, the Fed's preferred inflation gauge. | The inflation number the Fed watches most.
PPI | Producer Price Index, inflation at the wholesale level. | What businesses pay before prices reach shoppers.
NFP / jobs report | Nonfarm payrolls, the monthly U.S. jobs count. | How many jobs were added last month.
Treasury / T-bill / T-note | U.S. government debt. | Lending money to the U.S. government.
Yield curve | A chart of bond yields across maturities. | Short-term versus long-term interest rates.
Inverted yield curve | Short-term yields above long-term yields. | A pattern that has often come before recessions.
Soft landing / hard landing | Slowing the economy without or with a recession. | A gentle slowdown or a crash landing.
Stagflation | High inflation with weak growth. | Prices rising while the economy stalls.
QE / QT | Quantitative easing or tightening, the Fed adding or removing money by buying or shrinking bonds. | The Fed pumps money in or drains it out.
DXY | The U.S. Dollar Index. | How strong the dollar is against other major currencies.
Commodity | A raw material like oil, gold, or wheat. | Stuff pulled from the ground or grown.
Forex / FX | Foreign exchange, currency trading. | Trading one country's money for another.
Crypto | Digital currencies like Bitcoin. | Internet money.
Stablecoin | A crypto token pegged to a currency like the dollar. | A digital dollar.
"""

_REGULAR = """
Accumulation | Quiet buying by larger investors over time. | Big players slowly loading up.
Distribution | Quiet selling by larger investors over time. | Big players slowly unloading.
Shakeout | A drop that scares weak holders into selling. | Shaking out nervous traders before the next move.
Washout | A heavy selloff that clears out weak holders. | A flush that leaves fewer sellers behind.
Stop hunt / liquidity sweep | A quick move through a level that triggers stop orders. | Price dips just far enough to knock people out, then turns.
Coil | A tightening price range. | A spring being compressed.
Compression | Volatility shrinking. | The stock gets unusually quiet.
Expansion | Volatility growing. | The stock starts moving again.
Follow-through | Continued movement after a breakout. | The breakout keeps going.
Exhaustion | A move running out of buyers or sellers. | The trend is out of gas.
Climax | An extreme burst of volume and price at the end of a move. | The final frenzy.
Mean reversion | The idea that price returns toward its average. | What stretches too far tends to snap back.
Trend following | Trading in the direction of the trend. | Riding the wave.
Contrarian | Trading against the crowd. | Doing the opposite of what everyone else is doing.
Fade | Trading against a move. | Betting the move will reverse.
Chase | Buying after a big move has already happened. | Jumping in late.
Front-running | Trading ahead of an expected order or event. | Getting in before the crowd.
Knife edge | A situation that could break either way. | A coin flip with big consequences.
Binary event | An event with two very different outcomes. | A make-or-break moment, like a drug approval.
Gap and go | A gap that keeps moving in the same direction. | It opens strong and keeps running.
Gap and crap | A gap up that quickly reverses. | It opens strong and then falls apart.
Opening range / ORB | The high and low of the first minutes of trading, and a breakout from it. | Using the first few minutes as the day's battle lines.
Power hour | The last hour of the trading day. | The busy final stretch before the close.
Lunch chop | The quiet, directionless middle of the day. | The sleepy midday session.
MOC / MOO | Market on close / market on open orders. | Orders filled at the closing or opening auction.
HOD / LOD | High of day / low of day. | Today's top and bottom.
PDH / PDL | Previous day high / previous day low. | Yesterday's top and bottom.
PMH / PML | Premarket high / premarket low. | The early-morning top and bottom.
Timeframe / TF | The length of each chart bar. | A 5-minute chart or a daily chart.
Intraday | Within the trading day. | During today's session.
Session | One trading day. | One day the market is open.
Print | A recorded trade or a released data number. | The number that just came out.
Tick | The smallest price move. | One tiny step in price.
Lot | A standard trading quantity. | A bundle of shares or contracts.
Round lot / odd lot | 100 shares, or fewer than 100. | A standard block versus a smaller piece.
Notional | The total face value of a position. | The full dollar size of the bet.
Exposure | How much you have riding on something. | How exposed you are to a move.
Concentration | Having a lot of money in a few holdings. | Too many eggs in one basket.
Rebalancing | Adjusting holdings back to target weights. | Resetting your mix.
Correlation | How closely two assets move together. | Whether two things rise and fall in step.
Volatility drag | The way big swings reduce compounded returns. | Wild ups and downs eat into long-run growth.
Sharpe ratio | Return per unit of volatility. | How smooth the ride was for the return you got.
Sortino ratio | Return per unit of downside volatility. | Sharpe, but only punishing the bad swings.
Max drawdown | The largest peak-to-trough drop. | The worst fall along the way.
CAGR | Compound annual growth rate. | The steady yearly growth rate that gets you from start to finish.
Win rate / hit rate | The percent of trades that make money. | How often you are right.
Expectancy | The average expected result per trade. | What a typical trade is worth over many tries.
Profit factor / PF | Gross profits divided by gross losses. | Above 1 means the strategy made more than it lost.
Edge | A repeatable advantage. | The reason a strategy should work over time.
Overfitting / curve fitting | Tuning a strategy so tightly to the past that it fails later. | Memorizing old answers instead of learning the lesson.
In-sample / out-of-sample | Data used to build a strategy versus fresh data used to test it. | Practice questions versus the real exam.
Walk-forward | Repeatedly training on the past and testing on the next period. | Testing a strategy the way it would have been used live.
Look-ahead bias | Using information that was not available at the time. | Accidentally peeking at the future in a test.
Survivorship bias | Studying only companies that survived. | Ignoring the losers that disappeared.
z-score | How many standard deviations a value is from its average. | How unusual a reading is.
Standard deviation | A measure of how spread out values are. | How far things typically stray from average.
Percentile | Where a value ranks in a group. | The 90th percentile beats 90% of the group.
Median | The middle value. | The typical result, ignoring extremes.
Lookback | The past window used in a calculation. | How far back the math looks.
Analog | A past situation that resembles today. | A historical look-alike.
Regime | The prevailing market environment. | The current market weather.
Macro | The big economic picture. | Rates, inflation, jobs, and the whole economy.
Micro | Company-level details. | The individual business.
Breadth | How many stocks are participating in a move. | Whether the whole market is rising or just a few names.
Advance-decline line | A running total of rising minus falling stocks. | A scoreboard of how many stocks are joining in.
Equal weight / cap weight | Giving every stock the same share, or weighting by size. | Everyone equal, or the giants count more.
Market internals | Measures of what is happening under the index. | The health beneath the headline number.
Put/call ratio | Put volume divided by call volume. | Whether traders are buying more protection or more upside.
Fear and Greed Index | A gauge of market sentiment. | A mood ring for the market.
Short float | Short interest as a percent of float. | The share of tradable stock that is sold short.
Borrow fee / CTB | The cost to borrow shares for shorting. | The rent a short seller pays.
Hard to borrow / HTB | Shares that are scarce or costly to short. | Hard to find shares to bet against.
Utilization | The share of lendable stock currently borrowed. | How close the lending supply is to running out.
Naked short | Selling short without borrowing the shares. | Selling shares you never lined up.
Gamma squeeze | A rally fueled by market makers buying stock to hedge calls. | Options activity forces more buying of the stock.
Max pain | The price where the most options expire worthless. | A theory about where price may settle at expiration.
OPEX (options) | Options expiration day. | The day many options contracts end.
Triple witching | Quarterly expiration of stock options, index options, and index futures. | A busy, jumpy expiration day.
Pinning | Price sticking near a strike at expiration. | The stock gets glued to one price.
Straddle | Buying a call and a put at the same strike. | Betting on a big move in either direction.
Strangle | Buying an out-of-the-money call and put. | A cheaper bet on a big move either way.
Vertical spread | Buying and selling options of the same type at different strikes. | A capped-risk, capped-reward options trade.
Iron condor | Selling a call spread and a put spread. | Betting the stock stays in a range.
Butterfly | An options trade that profits if price lands near a target. | Betting the stock finishes at a specific price.
Calendar spread | Options with the same strike and different expirations. | Trading the difference in time.
Wheel strategy | Selling puts until assigned, then selling covered calls. | A loop of collecting option income on a stock.
Protective put | Buying a put on shares you own. | Insurance on your stock.
Collar | Owning stock, buying a put, and selling a call. | Locking the stock inside a price range.
Naked option | Selling an option without owning the underlying. | Taking on open-ended risk for income.
Synthetic | Combining options to mimic another position. | Building a copy of a stock position with options.
Intrinsic / extrinsic value | An option's exercise value and its time value. | What it is worth now plus what you pay for time left.
Moneyness | Where the strike sits relative to the stock price. | Whether an option is in, at, or out of the money.
IV rank / IV percentile | Where current implied volatility sits versus its past year. | Whether options are cheap or expensive right now.
Skew | Differences in implied volatility across strikes. | Which side of the market is paying up for protection.
Realized / historical volatility | The swings that actually happened. | How bumpy it really was.
GEX | Gamma exposure of options dealers. | An estimate of whether dealers will calm or amplify moves.
Unusual options activity / UOA | Options trades far larger than normal. | Someone making a big, odd options bet.
Sweep | An aggressive order that takes liquidity across exchanges. | A buyer or seller in a hurry.
Block trade | A very large single trade. | One giant order.
Flow | The direction of buying and selling. | Where the money is moving.
OBV | On-balance volume, a running total of volume on up and down days. | Whether volume is flowing in or out.
MFI | Money Flow Index, a volume-weighted RSI. | RSI that also counts how much was traded.
A/D line (accumulation/distribution) | An indicator of buying and selling pressure using price and volume. | Tracks whether money is quietly entering or leaving.
CMF | Chaikin Money Flow. | Another read on buying versus selling pressure.
PCV | Price-confirmed volume, the share of recent volume on up days. | Whether the busy days were up days.
Volume profile | Volume traded at each price level. | Shows which prices attracted the most trading.
POC | Point of control, the price with the most traded volume. | The busiest price in the range.
Value area | The price zone holding about 70% of traded volume. | Where most of the business was done.
VAH / VAL | Value area high and value area low. | The top and bottom of the busy zone.
HVN / LVN | High-volume and low-volume nodes. | Prices where trading was heavy or thin.
Anchored VWAP | VWAP started from a chosen event. | The average price paid since a key moment.
Stochastic | A 0–100 oscillator comparing the close to the recent range. | Shows whether price is closing near its highs or lows.
ADX | Average Directional Index, a measure of trend strength. | How strong the trend is, regardless of direction.
CCI | Commodity Channel Index, a momentum oscillator. | Measures how far price has stretched from its average.
Williams %R | A momentum oscillator similar to stochastic. | Another overbought/oversold gauge.
Ichimoku | A Japanese chart system with a shaded cloud. | An all-in-one trend map.
Fibonacci / Fib | Retracement levels based on Fibonacci ratios. | Common pullback zones like 38%, 50%, and 62%.
Keltner channel | A channel around an average based on ATR. | A volatility envelope around price.
Supertrend | A trend-following line based on ATR. | A line that flips sides when the trend changes.
Parabolic SAR | Dots that trail price to signal trend changes. | A trailing marker for trend direction.
Doji | A candle with nearly the same open and close. | A sign of indecision.
Hammer | A candle with a small body and long lower wick. | Sellers pushed down and buyers fought back.
Shooting star | A candle with a small body and long upper wick. | Buyers pushed up and sellers slammed it back.
Engulfing | A candle whose body covers the previous candle's body. | One side completely takes over.
Inside bar | A bar contained within the previous bar's range. | A pause inside yesterday's range.
Outside bar | A bar that exceeds the previous bar's high and low. | A wide, decisive bar.
Wedge | A narrowing, sloped price pattern. | Price squeezing in one direction before breaking.
Channel | Price moving between two parallel lines. | Price traveling down a hallway.
Pennant | A small triangle after a sharp move. | A brief squeeze before continuation.
Measured move | Projecting a target equal to a prior move. | Expecting the next leg to match the last one.
Elliott Wave | A theory that markets move in repeating wave patterns. | Counting waves in the trend.
Wyckoff | A method describing accumulation and distribution phases. | Reading how big players build and unload positions.
Spring | A brief drop below support that quickly recovers. | A fake breakdown before a rise.
Upthrust | A brief pop above resistance that fails. | A fake breakout before a drop.
SMC | Smart money concepts, a style focused on liquidity and order blocks. | Trying to trade where big players are thought to act.
Order block | A zone where large orders are believed to have been placed. | A suspected institutional buying or selling area.
FVG | Fair value gap, a three-candle imbalance. | A price gap left by a fast move.
BOS / CHoCH | Break of structure / change of character. | Signs the trend is continuing or turning.
Market structure | The pattern of highs and lows. | The shape of the trend.
Supply / demand zone | Areas where selling or buying overwhelmed the other side. | Where sellers or buyers previously took control.
EBITDA | Earnings before interest, taxes, depreciation, and amortization. | A rough view of operating profit before accounting and financing costs.
EBIT | Earnings before interest and taxes. | Operating profit.
EV | Enterprise value, market cap plus debt minus cash. | The cost to buy the whole company including its debt.
EV/EBITDA | Enterprise value divided by EBITDA. | A valuation that accounts for debt.
Book value | Assets minus liabilities. | The company's net worth on paper.
Tangible book | Book value minus intangible assets. | Net worth counting only hard assets.
Goodwill | The premium paid for an acquisition above its book value. | The extra paid for a brand or customer base.
Working capital | Current assets minus current liabilities. | The cash cushion for day-to-day operations.
Quick ratio | Liquid current assets divided by current liabilities. | Can the company pay near-term bills without selling inventory?
CapEx | Capital expenditures, spending on long-term assets. | Money spent on buildings, machines, and equipment.
OpEx (expenses) | Operating expenses. | The cost of running the business day to day.
COGS | Cost of goods sold. | The direct cost of making what was sold.
SG&A | Selling, general, and administrative expenses. | Overhead like salaries and marketing.
R&D | Research and development. | Spending on new products.
D&A | Depreciation and amortization. | Spreading the cost of assets over time.
SBC | Stock-based compensation. | Paying employees in stock.
GAAP / non-GAAP | Official accounting rules versus adjusted figures. | The official numbers versus the company's adjusted version.
Adjusted EPS | EPS with certain items removed. | The company's cleaned-up profit number.
Owner earnings | Cash a business can generate for owners after needed reinvestment. | The cash an owner could take out.
OE yield | Owner earnings divided by market cap. | Owner earnings as a percent of the company's price.
F-Score / Piotroski | A 0–9 score of financial health. | A checklist grade for the company's books. 7–9 is strong.
Altman Z-score | A score estimating bankruptcy risk. | A warning light for financial distress.
DCF | Discounted cash flow valuation. | Valuing a company by today's value of its future cash.
WACC | Weighted average cost of capital. | What the company pays to fund itself.
Intrinsic value | An estimate of what a business is truly worth. | The fair price you calculate.
Margin of safety | Buying well below estimated value. | Leaving room to be wrong.
Multiple | A valuation ratio like P/E. | The price tag relative to a business number.
Multiple expansion / compression | The market paying a higher or lower multiple. | Investors getting more or less generous.
Comps | Comparable companies. | Similar businesses used for comparison.
TAM | Total addressable market. | The biggest possible market for a product.
ARR / MRR | Annual or monthly recurring revenue. | Subscription income that repeats.
Churn | The rate customers leave. | How fast customers cancel.
Run rate | Current results projected over a year. | If this pace continued for a full year.
Burn rate | How fast a company spends cash. | How quickly the cash pile shrinks.
Runway | How long cash will last. | Months left before the money runs out.
Operating leverage | Profit growing faster than revenue as fixed costs are spread. | Extra sales drop mostly to profit.
Same-store sales | Sales at locations open at least a year. | Growth from existing stores.
Backlog | Orders received but not yet filled. | Work already lined up.
Inventory | Goods waiting to be sold. | Stock sitting on shelves.
Write-down / impairment | Reducing the recorded value of an asset. | Admitting something is worth less.
Restructuring | Reorganizing a business, often with cuts. | A company overhaul.
Turnaround | A struggling company recovering. | A comeback story.
Value trap | A cheap-looking stock that stays cheap or falls. | A bargain that is cheap for a reason.
GARP | Growth at a reasonable price. | Growth without overpaying.
Quality | Companies with strong profits, low debt, and stable results. | Well-run, sturdy businesses.
Factor | A trait that explains returns, like value or momentum. | A style of stock that tends to behave a certain way.
Dividend aristocrat | An S&P 500 company that raised its dividend for 25+ years. | A company with a long record of raising payouts.
Special dividend | A one-time extra dividend. | A bonus payout.
Yield trap | A high yield caused by a falling price and likely to be cut. | A juicy payout that may not last.
Preferred stock | Shares with priority dividends and limited upside. | A stock-bond hybrid.
Convertible | A bond or preferred share that can turn into stock. | Debt that can become shares.
Warrant | A company-issued right to buy shares at a set price. | A long-dated option issued by the company.
SPAC | Special purpose acquisition company, a shell that raises money to buy a business. | A blank-check company.
Direct listing | Going public without issuing new shares through underwriters. | Listing existing shares straight onto an exchange.
Underwriter | The bank that manages a securities offering. | The bank that brings a stock or bond to market.
Secondary offering | Selling additional shares after an IPO. | Another round of stock sales.
ATM offering | At-the-market offering, selling shares gradually into the market. | The company drips new shares into trading.
Shelf registration | Pre-approval to sell securities later. | Permission on file to raise money when needed.
PIPE | Private investment in public equity. | A private deal to buy shares of a public company.
13F | A quarterly filing of large funds' holdings. | A peek at what big funds owned last quarter.
13D / 13G | Filings for owners of more than 5% of a company. | Disclosure that someone owns a big stake.
Activist | An investor pushing a company to change. | A shareholder who demands changes.
Proxy | A shareholder vote by mail or online. | How shareholders vote on company matters.
Board | The directors overseeing a company. | The people who supervise the CEO.
C-suite | Top executives like CEO, CFO, COO. | The company's top bosses.
CEO / CFO | Chief executive officer / chief financial officer. | The boss and the money boss.
Sell-side / buy-side | Firms that produce research and sell securities versus firms that invest money. | The brokers and analysts versus the funds.
Initiation | An analyst starting coverage of a stock. | A new analyst opinion appears.
Street | Wall Street analysts and traders. | The professional crowd.
Institutional ownership | The percent of shares held by institutions. | How much of the company big funds own.
Insider ownership | The percent held by company insiders. | How much the bosses own.
Skin in the game | Having your own money at risk. | Putting your money where your mouth is.
"""

_LESS = """
Bag / bags | Shares you hold, often losers. | The stocks you are carrying.
Tendies | Slang for profits. | Winnings.
Stonks | A joking misspelling of stocks. | Stocks, said with irony.
Ape | A retail trader who piles into a hyped stock. | Someone who buys in aggressively with the crowd.
Degenerate / degen | A trader taking extreme risks. | A gambler in the market.
BTFD | Buy the dip, said more forcefully. | Buy the drop, emphatically.
ATH break | Price moving to a new all-time high. | Breaking into record territory.
Blue sky | Price above all prior highs with no overhead resistance. | Nothing overhead to stop it.
Overhead supply | Sellers waiting above the current price. | Trapped buyers who want out at breakeven.
Bagholding zone | A price area where many buyers are underwater. | Where lots of people are stuck losing.
Underwater | A position worth less than you paid. | Currently losing money.
Round trip | Watching a gain disappear back to where you started. | Up and all the way back down.
Give back | Losing part of an earlier gain. | Handing profits back.
Lock in | Securing a gain. | Taking the win.
Runner | A remaining piece of a position left to ride. | The part you keep in case it keeps going.
Add / adding | Increasing a position. | Buying more.
Starter position | A small first purchase. | Dipping a toe in.
Full port | Putting an entire account into one trade. | All in.
Lotto | A cheap, far out-of-the-money option. | A lottery ticket trade.
FDs | Slang for very short-dated options. | Extremely risky weekly options.
Theta gang | Traders who sell options to collect time decay. | People who get paid as options expire.
Printing | Making money quickly. | The trade is paying off fast.
Rekt | Suffering a large loss. | Wiped out.
Liquidated | Forced out of a leveraged position. | The broker or exchange closed you out.
Blown account | Losing most or all of a trading account. | Game over for that account.
Tilt | Emotional, revenge trading after a loss. | Trading angry.
Revenge trading | Trying to win back a loss immediately. | Chasing your losses.
Overtrading | Trading too often. | Forcing trades that are not there.
Analysis paralysis | Overthinking until you cannot act. | Stuck studying instead of deciding.
Confirmation bias | Only noticing information that supports your view. | Hearing only what you want to hear.
Anchoring | Fixating on a past price. | Refusing to let go of the price you remember.
Herding | Following the crowd. | Doing what everyone else is doing.
Recency bias | Assuming the recent past will continue. | Thinking yesterday's trend lasts forever.
Loss aversion | Feeling losses more strongly than gains. | Hating a loss more than you enjoy a win.
Sunk cost | Money already spent that cannot be recovered. | What is gone is gone.
Opportunity cost | What you give up by choosing one option. | The other thing your money could have done.
Dry powder | Cash held ready to invest. | Ammunition waiting on the sidelines.
Sidelines | Staying out of the market. | Watching without playing.
Cash is a position | Holding cash as a deliberate choice. | Doing nothing can be a strategy.
Buy and hold | Owning investments for a long time. | Buy it and leave it alone.
Set and forget | Investing and rarely checking. | Hands-off investing.
Boglehead | A follower of low-cost index investing. | A fan of simple index funds.
FIRE | Financial independence, retire early. | Saving aggressively to stop working sooner.
Passive / active | Tracking the market versus trying to beat it. | Riding along versus picking winners.
Stock picking | Choosing individual stocks. | Hand-selecting companies.
Thematic investing | Investing around a big idea or trend. | Betting on a theme like AI or clean energy.
Picks and shovels | Companies that supply a booming industry. | Selling tools to the gold miners.
Pure play | A company focused on one business. | A company that does just one thing.
Conglomerate | A company with many unrelated businesses. | One company owning lots of different businesses.
Sum of the parts / SOTP | Valuing each division separately and adding them. | Pricing the pieces one by one.
Holding company | A company that mainly owns other companies. | A parent that owns subsidiaries.
Subsidiary | A company owned by another. | A child company.
Joint venture / JV | A business shared by two or more companies. | A partnership project.
Synergy | Savings or gains expected from combining companies. | The hoped-for bonus from merging.
Accretive / dilutive | A deal that raises or lowers EPS. | Whether a deal helps or hurts per-share profit.
Tender offer | A public offer to buy shares at a set price. | An open invitation to sell your shares to a buyer.
Hostile takeover | An acquisition opposed by the target's management. | Buying a company that does not want to be bought.
Poison pill | A defense that makes a hostile takeover costly. | A booby trap against unwanted buyers.
Golden parachute | A large payout to executives if they lose their jobs in a takeover. | A cushy exit package.
LBO | Leveraged buyout, buying a company mostly with borrowed money. | Buying a business on credit.
Private equity / PE | Funds that buy and own private companies. | Investors who buy whole businesses.
Venture capital / VC | Funding for young startups. | Early money for new companies.
Unicorn | A private startup valued over $1 billion. | A rare, highly valued startup.
Pre-IPO | Before a company goes public. | Investing before the public listing.
Roadshow | Management presentations to investors before an offering. | The sales tour before an IPO.
Greenshoe | An option letting underwriters sell extra IPO shares. | A cushion to stabilize a new listing.
Pop (IPO) | The jump on a stock's first trading day. | The opening-day surge.
Quiet period | A time when a company limits public comments. | A stretch of enforced silence.
Blackout period | A time when insiders cannot trade. | Insiders are barred from trading around earnings.
10b5-1 plan | A prearranged insider trading schedule. | Insider sales set on autopilot.
Clawback | Taking back previously paid compensation. | Reclaiming a bonus.
Going concern | Doubt that a company can stay in business. | Auditors worry the company may not survive.
Chapter 11 | U.S. bankruptcy reorganization. | Bankruptcy while trying to restructure.
Bankruptcy / BK | Legal process for a company that cannot pay debts. | The company is out of money.
Distressed | A company or security in serious financial trouble. | Deeply troubled.
Default | Failing to pay debt. | Missing a loan payment.
Credit rating | A grade of a borrower's ability to repay. | A credit score for companies and governments.
Investment grade / IG | Bonds rated BBB- or higher. | Safer corporate debt.
High yield / HY / junk | Lower-rated bonds paying higher interest. | Riskier debt that pays more.
Credit spread | The extra yield over Treasuries. | The added pay for taking credit risk.
OAS | Option-adjusted spread. | A refined measure of credit spread.
Fallen angel | A bond downgraded from investment grade to junk. | A once-safe bond that lost its rating.
Coupon | The interest payment on a bond. | The bond's regular paycheck.
Par / face value | The amount repaid at bond maturity. | The bond's sticker value.
Maturity | The date a bond is repaid. | When the loan comes due.
Duration | A bond's sensitivity to interest-rate changes. | How much a bond's price moves when rates change.
YTM | Yield to maturity. | The yearly return if you hold the bond to the end.
Convexity | How a bond's duration changes as yields move. | The curve in a bond's price response.
Muni | Municipal bond issued by a state or city. | Local government debt, often tax-free.
TIPS | Treasury Inflation-Protected Securities. | Government bonds that adjust with inflation.
Real yield | Yield after inflation. | What you earn in actual buying power.
Risk-free rate | The return on very safe government debt. | The baseline return with almost no risk.
Equity risk premium | Extra return expected from stocks over safe bonds. | The bonus for taking stock risk.
Term premium | Extra yield for holding longer-term bonds. | Pay for locking money up longer.
2s10s | The gap between 10-year and 2-year Treasury yields. | A common read on the yield curve.
Steepening / flattening | The yield curve widening or narrowing. | Long rates pulling away from or closing in on short rates.
SOFR | Secured Overnight Financing Rate. | A key benchmark for overnight borrowing.
Repo / reverse repo | Short-term loans backed by securities. | Overnight borrowing between big financial players.
RRP | The Fed's reverse repo facility. | A place where cash is parked at the Fed.
TGA | Treasury General Account, the government's checking account at the Fed. | The U.S. government's bank balance.
Net liquidity | Fed balance sheet minus TGA and reverse repo. | An estimate of cash available to markets.
M2 | A broad measure of the money supply. | Cash, checking, and savings-like money in the economy.
Fed put | The belief the Fed will step in to support falling markets. | Expecting the Fed to rescue the market.
Pivot (Fed) | A shift in Fed policy direction. | The Fed changing course.
Dot plot | A chart of Fed officials' rate projections. | Where each Fed official thinks rates are going.
SEP | Summary of Economic Projections from the Fed. | The Fed's quarterly forecast sheet.
Forward guidance | Central bank hints about future policy. | The Fed telling markets what is likely next.
Terminal rate | The expected peak of a rate cycle. | Where rate hikes are expected to stop.
Neutral rate / r* | The rate that neither speeds up nor slows the economy. | The economy's cruising-speed interest rate.
Taper | Gradually reducing bond purchases. | Slowly taking the foot off the gas.
Basis trade | Trading the gap between a cash asset and its future. | Profiting from small price differences between related markets.
Carry trade | Borrowing in a low-rate currency to invest in a higher-yielding asset. | Borrow cheap, invest for more.
Unwind | Closing out a large position. | Taking a big trade apart.
Deleveraging | Reducing borrowed exposure. | Paying down or cutting leverage.
Contagion | Trouble spreading from one market to another. | Panic catching on.
Systemic risk | Risk that threatens the whole financial system. | A problem big enough to shake everything.
Black swan | A rare, unexpected, high-impact event. | A shock nobody saw coming.
Tail risk | The chance of an extreme outcome. | The danger at the far edges.
Fat tails | Extreme moves happening more often than a normal curve predicts. | Wild days are more common than textbooks say.
Flash crash | A sudden plunge that quickly recovers. | A brief free fall.
Melt-up | A rapid rise driven by investors rushing in. | A buying frenzy.
Short covering rally | A rise caused by shorts buying back. | Bears buying to escape.
Bear market rally | A temporary rise inside a bear market. | A hopeful bounce in a falling market.
Relief rally | A rise after feared news turns out less bad. | A sigh of relief in prices.
Santa Claus rally | A tendency for stocks to rise in late December and early January. | The holiday-season bump.
January effect | A historical tendency for small stocks to rise in January. | An early-year seasonal pattern.
Sell in May | The idea that summer months are weaker. | A seasonal saying about stepping aside in summer.
Window dressing | Funds adjusting holdings before reporting dates. | Tidying the portfolio for show.
Tax-loss harvesting | Selling losers to offset taxable gains. | Using losses to cut your tax bill.
Rebalance flows | Trading caused by funds resetting weights. | Forced buying and selling at period ends.
Index inclusion | A stock being added to an index. | Funds that track the index now have to buy it.
Passive flows | Money moving automatically into index funds. | Autopilot investing flows.
Buyback blackout | The period before earnings when companies pause buybacks. | Companies stop buying their own stock for a while.
Seasonality | Repeating calendar patterns. | Times of year that tend to behave a certain way.
Overnight risk | Risk from holding through the night. | What can happen while the market is closed.
Weekend risk | Risk from holding over the weekend. | News that lands while markets are shut.
Headline risk | Risk from sudden news. | A surprise headline moving the price.
Event risk | Risk tied to a scheduled event. | Danger around a known date.
Gap risk | Risk that price jumps past your stop. | Your stop may fill much worse after a gap.
Liquidity risk | Risk of not being able to exit easily. | Getting stuck in a trade.
Counterparty risk | Risk the other side fails to pay. | Worry that the other party cannot deliver.
Execution | How well an order is carried out. | The quality of your fill.
TWAP | Time-weighted average price. | Spreading an order evenly over time.
Iceberg order | A large order that shows only a small part. | A big order hiding most of its size.
Spoofing | Placing fake orders to mislead others, which is illegal. | Faking interest to trick traders.
Wash trading | Trading with yourself to fake volume, which is illegal. | Fake activity to look busy.
Painting the tape | Trading to create a misleading price impression. | Manipulating how the chart looks.
Insider trading (illegal) | Trading on material nonpublic information. | Using secret company information to trade.
MNPI | Material nonpublic information. | Important news the public does not have yet.
Front running (illegal) | A broker trading ahead of a client's order. | Cutting in line ahead of a customer.
Churning | Excessive trading by a broker to earn commissions. | A broker overtrading your account for fees.
FINRA | Financial Industry Regulatory Authority. | The watchdog for U.S. brokers.
SIPC | Protection if a brokerage firm fails. | A safety net for brokerage accounts.
Reg T | Federal rules on margin borrowing. | The basic rules for borrowing to buy stocks.
Reg SHO | Rules governing short selling. | The rulebook for shorting.
SSR | Short sale restriction after a 10% drop. | Limits on shorting a stock that just fell hard.
LULD | Limit up-limit down price bands. | Guardrails that pause a stock moving too fast.
FTD | Failure to deliver shares on settlement. | Shares that were not handed over on time.
Threshold list | Stocks with persistent failures to deliver. | A watchlist of settlement problems.
NBBO | National best bid and offer. | The best available price across exchanges.
PFOF | Payment for order flow. | Brokers getting paid to route your orders to a market maker.
ECN | Electronic communication network. | An electronic matching system for trades.
ATS | Alternative trading system. | A trading venue outside the main exchanges.
Maker / taker | Adding liquidity with a resting order versus removing it. | Waiting in line versus taking what is offered.
Rebate | A payment for providing liquidity. | A small reward for posting orders.
Latency | Delay in receiving data or sending orders. | Lag.
Co-location | Placing servers next to an exchange. | Sitting as close as possible for speed.
Arbitrage / arb | Profiting from price differences of the same asset. | Buying cheap here and selling dear there.
Merger arb | Trading the spread between a target's price and the deal price. | Betting a takeover will close.
Pairs trade | Going long one asset and short a related one. | Betting on the gap between two similar stocks.
Market neutral | Balancing longs and shorts to remove market exposure. | Trying to profit regardless of market direction.
Long/short | Holding both long and short positions. | Betting for some stocks and against others.
Stat arb | Statistical arbitrage. | Computer-driven trading of small mispricings.
Dispersion | How widely individual stock returns differ. | Whether stocks move together or scatter.
Crowded trade | A position held by too many investors. | Everyone is on the same side of the boat.
Consensus trade | The widely agreed-upon bet. | What most people are betting on.
Pain trade | The move that hurts the most investors. | The direction that catches the crowd off guard.
Positioning | How investors are currently allocated. | Where the crowd's money is sitting.
CTA | Commodity trading advisor, often a trend-following fund. | Systematic funds that chase trends.
Vol control | Funds that adjust exposure based on volatility. | Funds that sell when markets get jumpy.
Risk parity | Allocating so each asset contributes similar risk. | Balancing risk instead of dollars.
60/40 | A portfolio of 60% stocks and 40% bonds. | The classic balanced mix.
Rebalancing premium | Gains from periodically resetting weights. | A small benefit from buying low and selling high on a schedule.
Dollar volume | Price times shares traded. | The dollar amount changing hands.
ADV | Average daily volume. | Typical daily trading activity.
Turnover | How often holdings or shares change hands. | How frequently things are traded.
Free float | Shares truly available to trade. | Shares not locked up by insiders.
Dual-class shares | Share classes with different voting rights. | Some shares get more votes than others.
Voting rights | The right to vote on company matters. | Your say as an owner.
Record date | The date used to determine who receives a dividend. | The cutoff list for the payout.
Payable date | The day a dividend is paid. | Payday for the dividend.
Stock dividend | A dividend paid in extra shares. | Getting more shares instead of cash.
Rights offering | Letting existing holders buy new shares, often at a discount. | A members-only chance to buy more.
Tender / Dutch auction | A buyback where holders bid prices. | Shareholders name their selling price.
"""

_SPECIALIST = """
IC | Information coefficient, the correlation between a forecast and what happened. | How well a signal's ranking matched later results.
Rank IC | Spearman correlation between predicted and actual ranks. | Whether the order of your picks matched the outcome.
Residual | The part of a return not explained by the market or sector. | The stock's own move after removing the group's move.
Excess return / XS | Return above a benchmark. | How much you beat the comparison by.
Idiosyncratic | Specific to one company. | Unique to that stock.
Systematic | Driven by broad market forces or by fixed rules. | Market-wide, or rules-based.
Cross-sectional | Comparing many stocks at one time. | Ranking the whole field on the same day.
Time series | Data tracked over time. | A history of one thing.
Stationarity | Statistical properties staying stable over time. | The pattern's behavior does not drift.
Autocorrelation | A series correlating with its own past. | Whether today's move echoes yesterday's.
Cointegration | Two prices that stay linked over the long run. | Two assets tied together by an invisible leash.
Heteroskedasticity | Volatility that changes over time. | Calm stretches followed by wild ones.
Kurtosis | A measure of how heavy the tails of a distribution are. | How prone something is to extreme moves.
Skewness | Asymmetry in a distribution. | Whether big moves lean up or down.
VaR | Value at risk, an estimated loss threshold. | A bad-day loss estimate.
CVaR / expected shortfall | Average loss beyond the VaR threshold. | How bad the worst days get on average.
Monte Carlo | Simulating many random outcomes. | Running thousands of what-if scenarios.
Kelly criterion | A formula for sizing bets based on edge and odds. | A math rule for how much to wager.
Calmar ratio | Return divided by max drawdown. | Return compared with the worst drop.
Information ratio | Excess return divided by tracking error. | How consistently a manager beats the benchmark.
Tracking error | How much a portfolio deviates from its benchmark. | How far it strays from the index.
Beta-adjusted | Scaled for market sensitivity. | Put on equal footing for risk.
Delta hedging | Offsetting option exposure with the underlying. | Neutralizing directional risk.
Gamma scalping | Trading the underlying to profit from gamma while hedged. | Harvesting swings around a hedged option.
Vanna / charm | Second-order option sensitivities to volatility and time. | Subtle forces that shift dealer hedging.
Vomma | Sensitivity of vega to volatility. | How volatility sensitivity itself changes.
Rho | Option sensitivity to interest rates. | How rates affect an option's price.
Term structure | Prices or volatility across different maturities. | The curve from near-term to long-term.
Contango | Futures priced above the spot price. | Later delivery costs more than now.
Backwardation | Futures priced below the spot price. | Later delivery costs less than now.
Roll yield | Gain or loss from rolling futures contracts. | The hidden cost or benefit of staying in futures.
Spot | The current cash price. | Today's price for immediate delivery.
Forward | A private contract for future delivery. | A custom futures-like deal.
Swap | An agreement to exchange cash flows. | Two parties trading payment streams.
CDS | Credit default swap, insurance against default. | Insurance on someone else's debt.
Perpetual / perp | A futures contract with no expiration, common in crypto. | A futures bet that never expires.
Funding rate | Payments between long and short perp holders. | The fee that keeps perps near the spot price.
Mark price | A reference price used for margin. | The price used to judge your position.
Liquidation cascade | Forced selling triggering more forced selling. | A domino effect of margin blowups.
Open interest flush | A sharp drop in open interest. | Leveraged bets getting cleared out.
Basis point value / DV01 | Dollar change for a 1 bp move in yield. | How much a tiny rate move is worth.
Convexity hedging | Hedging that can amplify bond moves. | Hedging flows that push yields further.
Swap spread | The gap between swap rates and Treasury yields. | A read on bank funding and bond demand.
FRA / OIS | Forward rate agreements and overnight index swaps. | Tools for betting on or hedging future rates.
FedWatch | CME's tool showing rate-move odds from futures. | The market's betting odds on the next Fed move.
ZQ | The ticker root for 30-day fed funds futures. | The futures used to price Fed expectations.
ES / NQ / YM / RTY | E-mini futures on the S&P 500, Nasdaq-100, Dow, and Russell 2000. | The main stock index futures.
CL / GC / SI | Crude oil, gold, and silver futures. | Commodity futures tickers.
Russell 2000 / RUT / IWM | An index of about 2,000 small U.S. companies. | The small-cap scoreboard.
SOX / SMH | Semiconductor index and a related ETF. | The chip-stock gauge.
XLF / XLE / XLK | Sector ETFs for financials, energy, and technology. | One-ticker ways to trade a sector.
TLT / IEF / SHY | Long, intermediate, and short Treasury ETFs. | Bond ETFs by maturity.
HYG / JNK / LQD | High-yield and investment-grade corporate bond ETFs. | Corporate bond baskets.
GLD / SLV / USO / UNG | ETFs tied to gold, silver, oil, and natural gas. | Commodity exposure in stock form.
VXX / UVXY | Products tied to VIX futures. | Ways to trade fear that tend to decay over time.
Leveraged ETF | An ETF aiming for 2x or 3x daily returns. | A turbocharged fund that can decay if held long.
Inverse ETF | An ETF that moves opposite its index. | A fund that rises when the index falls.
Decay (ETF) | Value erosion from daily resetting. | Why leveraged funds leak value over time.
NAV | Net asset value per fund share. | What the fund's holdings are worth per share.
Premium / discount to NAV | Trading above or below net asset value. | Paying more or less than the holdings are worth.
Creation / redemption | How ETF shares are added or removed. | The mechanism that keeps ETFs near fair value.
Authorized participant / AP | A firm that creates and redeems ETF shares. | The wholesaler behind an ETF.
CEF | Closed-end fund. | A fund with a fixed number of shares that trades on an exchange.
ETN | Exchange-traded note, an unsecured debt tracking an index. | An IOU from a bank that follows an index.
BDC | Business development company. | A firm that lends to or invests in smaller private businesses.
MLP | Master limited partnership. | A partnership, often in energy pipelines, that pays distributions.
K-1 | A tax form for partnership income. | Extra tax paperwork from some funds.
Interval fund | A fund that only allows periodic withdrawals. | A fund you can exit only at set times.
Prime broker | A bank serving hedge funds with custody and lending. | The back office for big funds.
Securities lending | Lending shares to short sellers for a fee. | Renting out your shares.
Rehypothecation | Reusing client collateral for further borrowing. | Collateral being pledged again.
Haircut | A discount applied to collateral value. | Counting an asset for less than its price.
Initial / maintenance margin | Margin needed to open and to keep a position. | The deposit to start and the minimum to stay in.
Portfolio margin | Margin based on overall portfolio risk. | Margin that considers how positions offset.
Cross margin | Sharing margin across positions. | One pool of collateral for several trades.
SPAN | A futures margin calculation method. | How futures exchanges estimate required margin.
Clearinghouse | The entity that guarantees trades settle. | The middle party that makes sure both sides get paid.
Custodian | A firm that holds assets for safekeeping. | The vault keeper.
Transfer agent | The firm that records share ownership. | The official shareholder record keeper.
CUSIP / ISIN | Identification codes for securities. | Serial numbers for stocks and bonds.
DTC (clearing) | Depository Trust Company, which holds securities electronically. | The central vault for U.S. securities.
Settlement | Final exchange of cash and securities. | When the trade is officially completed.
Ex-rights / ex-date | The date a security trades without a certain entitlement. | After this day the buyer misses the benefit.
Corporate action | An event like a split, dividend, or merger. | Something the company does that changes your shares.
Adjusted close | Historical prices adjusted for splits and dividends. | Prices cleaned up so history compares fairly.
Total return | Price change plus reinvested dividends. | The full return including payouts.
Price return | Price change only. | Return ignoring dividends.
Accrual | Accounting recognition before cash moves. | Booking it before the cash arrives.
Deferred revenue | Cash received for services not yet delivered. | Prepaid customer money.
Receivables / payables | Money owed to and by the company. | Unpaid customer bills and unpaid supplier bills.
DSO | Days sales outstanding. | How long customers take to pay.
Inventory turnover | How often inventory is sold and replaced. | How fast goods move off the shelf.
Cash conversion cycle | Time to turn spending on inventory back into cash. | How long cash is tied up in operations.
NOPAT | Net operating profit after tax. | Operating profit after taxes, ignoring financing.
Invested capital | Debt plus equity used in the business. | The money put to work.
ROCE | Return on capital employed. | Profit relative to long-term funding.
Incremental margin | Extra profit from extra revenue. | How profitable each new dollar of sales is.
Contribution margin | Revenue minus variable costs. | What each sale contributes toward fixed costs.
Unit economics | Profitability of one unit or customer. | Whether each sale makes money.
LTV / CAC | Lifetime value and customer acquisition cost. | What a customer is worth versus what it costs to get one.
NRR | Net revenue retention. | Whether existing customers spend more or less over time.
Bookings / billings | Contracted sales and invoiced amounts. | Sales signed and sales billed.
RPO | Remaining performance obligations. | Contracted revenue still to be recognized.
Deferred tax | Tax timing differences on the balance sheet. | Taxes shifted between periods.
Noncontrolling interest | The portion of a subsidiary owned by others. | The slice of a child company someone else owns.
Treasury stock | Shares a company has bought back. | Shares sitting in the company's own vault.
Diluted EPS | EPS assuming options and convertibles become shares. | The more conservative per-share profit.
Basic EPS | EPS using current shares outstanding. | Per-share profit before potential new shares.
Pro forma | Figures presented as if an event had already happened. | A what-if version of the numbers.
Restatement | Correcting previously reported financials. | Redoing the books after an error.
Material weakness | A serious flaw in financial controls. | A red flag in how the books are kept.
Auditor | An outside firm that checks financial statements. | The independent book checker.
Forensic accounting | Digging for manipulation in financials. | Detective work on the numbers.
Channel stuffing | Pushing excess product to distributors to inflate sales. | Faking demand by overshipping.
Cookie jar reserves | Smoothing earnings by shifting reserves. | Hiding profit now to use later.
Big bath | Taking large write-offs at once. | Clearing out bad news in one go.
Off-balance-sheet | Obligations not shown directly on the balance sheet. | Hidden commitments.
Covenant | A condition in a loan agreement. | Rules a borrower must follow.
Refinancing | Replacing old debt with new debt. | Swapping one loan for another.
Maturity wall | A large amount of debt coming due at once. | A pile of loans due around the same time.
Leverage ratio | Debt relative to earnings or equity. | How indebted a company is.
Interest coverage | Earnings divided by interest expense. | How easily profits cover interest payments.
Net debt | Debt minus cash. | What is owed after using cash on hand.
Liquidity runway | Cash plus available credit. | How long the company can keep going.
Revolver | A revolving credit line. | A corporate credit card.
Term loan | A loan repaid over a set schedule. | A standard installment loan.
Senior / subordinated debt | Debt paid first versus later in line. | Who gets paid first if things go wrong.
Capital structure | The mix of debt and equity. | How a company is financed.
Waterfall | The order in which claimants are paid. | The payout pecking order.
Mezzanine | Financing between debt and equity. | A middle layer of funding.
PIK | Payment in kind, interest paid with more debt. | Paying interest by owing more.
Distressed debt | Debt of troubled companies bought cheaply. | Bargain hunting in troubled loans.
Special situations | Investing around unusual corporate events. | Trading odd one-off events.
Event-driven | Investing around catalysts like mergers. | Trading specific upcoming events.
Sum-of-squares / R² | How much of a move is explained by a model. | How well the model fits.
Regression | Fitting a relationship between variables. | Drawing the best-fit line through data.
Multicollinearity | Predictors that overlap heavily. | Inputs that repeat the same information.
p-value | The probability of seeing a result by chance. | How likely it is that the finding is luck.
Confidence interval | A range likely to contain the true value. | The margin of error.
Bootstrap | Resampling data to estimate uncertainty. | Reusing samples to test reliability.
Regime switching | Models that change behavior by market state. | Different rules for different markets.
Hidden Markov model | A model inferring unseen states. | Guessing the hidden market mode.
Kalman filter | A method for estimating a changing hidden value. | Smoothing noisy data while tracking change.
PCA | Principal component analysis. | Boiling many variables into a few drivers.
Clustering | Grouping similar items. | Sorting stocks into look-alike groups.
Feature | An input to a model. | A clue the model uses.
Label | The outcome a model tries to predict. | The answer being predicted.
Cross-validation | Testing a model on rotating held-out slices. | Repeated practice exams.
Leakage | Future or test information slipping into training. | Cheating the test by accident.
Embargo / purging | Removing overlapping samples around test periods. | Keeping training and testing cleanly separated.
Slippage model | An estimate of execution costs in a backtest. | Accounting for real-world fill costs.
Market impact | The price move caused by your own order. | Your trade pushing the price against you.
Implementation shortfall | The gap between decision price and actual fill. | What you lost between deciding and executing.
Participation rate | Your share of total volume. | How big your order is relative to the market.
Microstructure | The mechanics of how trades occur. | The plumbing of the market.
Queue position | Your place in line at a price level. | How soon your limit order will fill.
Adverse selection | Getting filled mainly when the price is about to move against you. | Only getting filled on the bad trades.
Toxicity (order flow) | Flow that tends to precede adverse moves. | Trading against people who know more.
Order flow imbalance | The difference between buying and selling pressure. | Which side is pushing harder.
Footprint chart | A chart showing volume at bid and ask inside each bar. | An X-ray of buying and selling inside candles.
Cumulative delta | Running total of aggressive buying minus selling. | A tally of who is hitting the market harder.
Absorption | Large passive orders soaking up aggressive flow. | A big player quietly taking the other side.
DOM | Depth of market. | The ladder of bids and asks.
Time and sales | A list of executed trades. | The scrolling record of trades.
Auction market theory | Viewing markets as auctions seeking fair value. | Price searches for where buyers and sellers agree.
Initial balance | The range of the first hour of trading. | The opening hour's boundaries.
Single prints | Prices touched only briefly in a profile. | Thin spots left by fast moves.
Poor high / poor low | A flat extreme suggesting unfinished business. | A high or low that may get revisited.
Excess (profile) | A sharp rejection tail at an extreme. | A clear sign the auction ended there.
Naked POC | A prior point of control not yet revisited. | An old busy price that has not been retested.
Composite profile | A volume profile over many sessions. | The longer-term map of busy prices.
Gann | A geometric charting method. | An old-school angle-based charting style.
Harmonic patterns | Chart patterns defined by Fibonacci ratios. | Named shapes like Gartley and Bat.
Renko | Bricks drawn only after a set price move. | A chart that ignores time.
Heikin Ashi | Smoothed candles. | Candles averaged to show trends more clearly.
Point and figure | A chart of X and O columns ignoring time. | A classic chart of price reversals.
Market profile / TPO | Time spent at each price. | Where price lingered during the session.
Hurst exponent | A measure of trend persistence or mean reversion. | Whether a series tends to trend or snap back.
Fractal | Repeating patterns across scales. | Similar shapes on different timeframes.
Entropy | A measure of randomness. | How unpredictable a series is.
Seasonal adjustment | Removing regular calendar effects from data. | Stripping out the usual holiday swings.
Diffusion index | The share of components rising. | How widespread a change is.
PMI | Purchasing Managers' Index. | A survey of business activity; above 50 means expansion.
ISM | Institute for Supply Management surveys. | Closely watched U.S. business surveys.
JOLTS | Job openings and labor turnover survey. | How many jobs are open.
Initial claims | Weekly new unemployment filings. | A quick weekly read on layoffs.
U-3 / U-6 | Official and broader unemployment rates. | The headline jobless rate and a wider one.
Core inflation | Inflation excluding food and energy. | Inflation without the jumpiest items.
Supercore | Services inflation excluding housing. | A narrow inflation gauge the Fed has watched.
Breakeven inflation | Inflation implied by TIPS versus regular Treasuries. | The market's inflation forecast.
Output gap | The difference between actual and potential output. | Whether the economy is running hot or cold.
NAIRU | The unemployment rate consistent with stable inflation. | The jobless rate thought to keep inflation steady.
Phillips curve | The relationship between unemployment and inflation. | The tradeoff between jobs and prices.
Fiscal policy | Government spending and taxation. | What Congress and the Treasury do with money.
Monetary policy | Central bank control of rates and money. | What the Fed does.
Deficit / surplus | Spending more or less than revenue. | Coming up short or having extra.
Debt-to-GDP | Government debt relative to the economy. | How big the debt is compared with national income.
Crowding out | Government borrowing pushing up rates for others. | Government soaking up available capital.
Tariff | A tax on imports. | A fee on goods coming from abroad.
Trade balance | Exports minus imports. | Whether a country sells more than it buys.
Current account | A broad measure of trade and income flows. | A country's overall dealings with the world.
Devaluation | A drop in a currency's value. | A currency getting weaker.
Currency peg | Fixing a currency to another. | Tying one currency to another.
Reserve currency | A currency widely held by central banks. | The world's go-to money, mainly the dollar.
Petrodollar | Oil trade settled in dollars. | Oil priced and paid in dollars.
EM / DM | Emerging and developed markets. | Growing economies and established ones.
Frontier market | A smaller, less developed market. | The least developed investable markets.
Sovereign debt | Government debt. | A country's borrowing.
BRICS | A group of major emerging economies. | Brazil, Russia, India, China, South Africa, and newer members.
OPEC | Organization of the Petroleum Exporting Countries. | The oil producers' club.
Crack spread | The margin between crude oil and refined products. | Refiners' profit margin.
Spark spread | The margin between power prices and fuel costs. | Power generators' margin.
Backward-looking / forward-looking | Based on the past or on expectations. | Rearview mirror versus windshield.
Nowcast | An estimate of current conditions before official data. | A real-time guess of today's economy.
Leading / lagging indicator | Data that moves before or after the economy. | Early warnings versus confirmations.
Soft data / hard data | Surveys versus measured activity. | Opinions versus actual numbers.
Revision | A later update to previously released data. | The corrected number.
Seasonally adjusted annual rate / SAAR | A monthly figure scaled to a yearly pace. | What the year would look like at this month's pace.
"""


def _parse(block: str) -> list[tuple[str, str, str]]:
    rows = []
    for line in block.strip().splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3 or not all(parts):
            raise ValueError(f"Bad lingo line: {line}")
        rows.append((parts[0], parts[1], parts[2]))
    return rows


TIERS = [
    ("Most common", "Everyday words you hear on the news and in any trading app.",
     "#3fbf7f", _parse(_EVERYDAY)),
    ("Common", "Regular terms in charts, earnings reports, and brokerage screens.",
     "#7FD4FF", _parse(_COMMON)),
    ("Regular trader talk", "Language active traders and analysts use often.",
     "#FFD15C", _parse(_REGULAR)),
    ("Less common", "Slang, market plumbing, and macro terms you meet now and then.",
     "#F0A6FF", _parse(_LESS)),
    ("Least common", "Specialist, quant, and professional jargon.",
     "#FF8FA3", _parse(_SPECIALIST)),
]


def _esc(s) -> str:
    return _html.escape("" if s is None else str(s), quote=True)


def _show(markup: str) -> None:
    if hasattr(st, "html"):
        st.html(markup)
    else:
        st.markdown(markup.replace("$", "&#36;"), unsafe_allow_html=True)


def _palette(look: str) -> dict:
    if look == "Fortune":
        return dict(bg="#FFFCF6", ink="#2C2416", muted="#5C5346", line="#E3D5BE",
                    head="#5C3A1A", tag="#8A6A2F")
    if look == "Private Bank":
        return dict(bg="#121C30", ink="#F3EDE2", muted="#A7A297", line="#3E3424",
                    head="#E0C37A", tag="#C6A15B")
    return dict(bg="#0c1829", ink="#EAF2FF", muted="#9aa8bd", line="#1d2b40",
                head="#F6F4E9", tag="#67E8F9")


def _matcher(q: str):
    """Match from the start of a word, so 'rsi' skips 'diversification'."""
    pat = re.compile(r"(?<![a-z0-9])" + re.escape(q))
    return lambda text: pat.search(text.lower()) is not None


def render_lingo(look: str = "Neon Dream") -> None:
    pal = _palette(look)
    total = sum(len(rows) for *_, rows in TIERS)
    st.caption(
        f"{total} stock-market terms, slang, and shorthand, grouped from the "
        "most common to the least common. Each one has a definition and a "
        "plain-English meaning."
    )
    names = ["All"] + [t[0] for t in TIERS]
    c1, c2 = st.columns([2, 1])
    with c1:
        query = st.text_input("Search lingo", key="lingo_q",
                              placeholder="Try RSI, bagholder, or dividend")
    with c2:
        pick = st.selectbox("Usage", names, key="lingo_tier")
    q = (query or "").strip().lower()
    hit = _matcher(q)

    shown = 0
    for rank, (name, blurb, color, rows) in enumerate(TIERS, 1):
        if pick not in ("All", name):
            continue
        hits = [r for r in rows if not q or any(hit(part) for part in r)]
        if not hits:
            continue
        if q:
            hits.sort(key=lambda r: (not r[0].lower().startswith(q), not hit(r[0])))
        shown += len(hits)
        accent = pal["tag"] if look in ("Fortune", "Private Bank") else color
        cards = []
        for term, definition, easy in hits:
            cards.append(
                f"<div style='background:{pal['bg']};color:{pal['ink']};"
                f"border:1px solid {pal['line']};border-left:3px solid {accent};"
                f"border-radius:10px;padding:10px 12px;min-width:0'>"
                f"<div style='font-weight:800;font-size:15px;color:{pal['head']}'>{_esc(term)}</div>"
                f"<div style='font-size:13px;line-height:1.45;margin-top:4px;color:{pal['ink']}'>"
                f"<b>Definition:</b> {_esc(definition)}</div>"
                f"<div style='font-size:13px;line-height:1.45;margin-top:4px;color:{pal['muted']}'>"
                f"<b>In plain English:</b> {_esc(easy)}</div>"
                f"</div>"
            )
        _show(
            f"<div style='margin:14px 0 8px;border-left:4px solid {accent};padding-left:10px'>"
            f"<div style='font-weight:800;font-size:18px;color:{pal['head']}'>"
            f"{rank}. {_esc(name)} · {len(hits)}</div>"
            f"<div style='font-size:13px;color:{pal['muted']};margin-top:2px'>{_esc(blurb)}</div>"
            f"</div>"
            f"<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(min(280px,100%),1fr));"
            f"gap:8px;margin-bottom:8px'>{''.join(cards)}</div>"
        )
    if not shown:
        st.info("No lingo matched that search.")
    elif q:
        st.caption(f"{shown} matching term{'s' if shown != 1 else ''}.")
