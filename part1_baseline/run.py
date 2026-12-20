import asyncio,sys
from common.parse import parse
from .graph import graph

if __name__=="__main__":
    print(asyncio.run(graph.ainvoke({"constraints":parse(" ".join(sys.argv[1:])).model_dump()}))["final_response"])
