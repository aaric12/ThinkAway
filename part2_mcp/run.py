import asyncio,sys,logging
from langchain_mcp_adapters.tools import load_mcp_tools
from .mcp_client import build_client
from .graph import build_graph


async def main():
    async with build_client().session("tripmate") as session:
        tools=await load_mcp_tools(session)
        result=await build_graph(tools).ainvoke({"user_query":" ".join(sys.argv[1:])})
        print(result["final_response"])


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
