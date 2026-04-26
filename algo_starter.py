import os
from algo_single import AlgoRunner, AppConfig, StrategyRegistry, OrderManager

# Backward compat
Controller = AlgoRunner


def main():
    config = AppConfig.from_xml("config.xml")
    config.db_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), config.db_dir))
    symbol_info = { "symbol": config.symbol, "instrument_type": config.instrument_type }

    order_mgr = OrderManager(mode='paper')
    runner = AlgoRunner(symbol_info, config, order_manager=order_mgr)
    runner.run()


if __name__ == "__main__":
    main()
